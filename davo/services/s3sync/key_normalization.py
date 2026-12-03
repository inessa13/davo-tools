import re
import unicodedata
from dataclasses import dataclass

import boto.exception

STATUS_NON_NFC = "non-nfc"
STATUS_DUPLICATE = "duplicate"
STATUS_CONFLICT = "conflict"
STATUS_UNVERIFIABLE = "unverifiable"

_MD5_ETAG_RE = re.compile(r"[0-9a-fA-F]{32}")
_BOTO_ERRORS = (
    boto.exception.BotoClientError,
    boto.exception.BotoServerError,
    boto.exception.PleaseRetryException,
    OSError,
)


def canonical_key(name):
    """Return the NFC representation used for new S3 keys."""
    return unicodedata.normalize("NFC", name)


def is_nfc(name):
    """Return whether *name* is already in canonical NFC form."""
    return name == canonical_key(name)


def comparison_key(name, ignore_case=False):
    """Return the canonical identity used by diff operations."""
    name = canonical_key(name)
    return name.lower() if ignore_case else name


def prefix_variants(prefix):
    """Return unique NFC and NFD forms of an S3 prefix."""
    variants = (
        unicodedata.normalize("NFC", prefix),
        unicodedata.normalize("NFD", prefix),
    )
    return tuple(dict.fromkeys(variants))


def md5_etag(etag):
    """Return a normalized single-part MD5 ETag, if available."""
    if etag and etag.startswith('"') and etag.endswith('"'):
        etag = etag[1:-1]
    if etag and _MD5_ETAG_RE.fullmatch(etag):
        return etag.lower()
    return None


@dataclass(frozen=True)
class KeyIssue:
    canonical_name: str
    keys: tuple
    status: str

    @property
    def names(self):
        return tuple(key.name for key in self.keys)


@dataclass(frozen=True)
class RepairOutcome:
    issue: KeyIssue
    resolved: bool
    changed: bool = False
    message: str = ""


def audit_keys(keys):
    """Group non-NFC keys and classify canonical-name conflicts."""
    groups = {}
    for key in keys:
        groups.setdefault(canonical_key(key.name), []).append(key)

    issues = []
    for canonical_name, group in sorted(groups.items()):
        if all(key.name == canonical_name for key in group):
            continue
        group = tuple(sorted(group, key=lambda key: key.name))
        issues.append(
            KeyIssue(
                canonical_name=canonical_name,
                keys=group,
                status=_classify_group(group),
            )
        )
    return issues


def _classify_group(keys):
    if len(keys) == 1:
        return STATUS_NON_NFC
    if len({key.size for key in keys}) != 1:
        return STATUS_CONFLICT
    etags = [md5_etag(key.etag) for key in keys]
    if any(etag is None for etag in etags):
        return STATUS_UNVERIFIABLE
    if len(set(etags)) != 1:
        return STATUS_CONFLICT
    return STATUS_DUPLICATE


def repair_issue(  # pylint: disable=too-many-return-statements
    bucket, bucket_name, issue
):
    """Repair one audited group without overwriting or unsafe deletion."""
    if issue.status in {STATUS_CONFLICT, STATUS_UNVERIFIABLE}:
        return RepairOutcome(
            issue=issue,
            resolved=False,
            message="content differs or cannot be verified by MD5 ETag",
        )

    fresh_keys = []
    for key in issue.keys:
        try:
            fresh = bucket.get_key(key.name)
        except _BOTO_ERRORS as exc:
            return RepairOutcome(
                issue=issue,
                resolved=False,
                message="source lookup failed: {}".format(exc),
            )
        if fresh is None:
            return RepairOutcome(
                issue=issue,
                resolved=False,
                message="source disappeared during repair",
            )
        fresh_keys.append(fresh)

    refreshed = KeyIssue(
        canonical_name=issue.canonical_name,
        keys=tuple(fresh_keys),
        status=_classify_group(fresh_keys),
    )
    if refreshed.status in {STATUS_CONFLICT, STATUS_UNVERIFIABLE}:
        return RepairOutcome(
            issue=refreshed,
            resolved=False,
            message="source metadata changed during repair",
        )

    canonical = next(
        (
            key
            for key in fresh_keys
            if key.name == issue.canonical_name
        ),
        None,
    )
    changed = False
    if canonical is None:
        source = min(fresh_keys, key=lambda key: key.name)
        if md5_etag(source.etag) is None:
            return RepairOutcome(
                issue=refreshed,
                resolved=False,
                message="source ETag is not a single-part MD5",
            )
        try:
            target = bucket.get_key(issue.canonical_name)
        except _BOTO_ERRORS as exc:
            return RepairOutcome(
                issue=refreshed,
                resolved=False,
                message="NFC target lookup failed: {}".format(exc),
            )
        if target is not None:
            return RepairOutcome(
                issue=refreshed,
                resolved=False,
                message="NFC target appeared during repair",
            )
        try:
            copied = source.copy(
                bucket_name,
                issue.canonical_name,
                metadata=None,
                preserve_acl=True,
                encrypt_key=False,
                validate_dst_bucket=True,
            )
        except _BOTO_ERRORS as exc:
            return RepairOutcome(
                issue=refreshed,
                resolved=False,
                message="S3 copy failed: {}".format(exc),
            )
        if not copied:
            return RepairOutcome(
                issue=refreshed,
                resolved=False,
                message="S3 copy failed",
            )
        changed = True
        try:
            canonical = bucket.get_key(issue.canonical_name)
        except _BOTO_ERRORS as exc:
            return RepairOutcome(
                issue=refreshed,
                resolved=False,
                changed=True,
                message="copied target lookup failed: {}".format(exc),
            )
        if not _same_content(source, canonical):
            return RepairOutcome(
                issue=refreshed,
                resolved=False,
                changed=True,
                message="copied target could not be verified; sources kept",
            )
    if not all(_same_content(canonical, key) for key in fresh_keys):
        return RepairOutcome(
            issue=refreshed,
            resolved=False,
            changed=changed,
            message="duplicate verification failed; sources kept",
        )

    for key in fresh_keys:
        if key.name != issue.canonical_name:
            try:
                key.delete()
                changed = True
            except _BOTO_ERRORS as exc:
                return RepairOutcome(
                    issue=refreshed,
                    resolved=False,
                    changed=changed,
                    message="legacy key deletion failed: {}".format(exc),
                )
    return RepairOutcome(issue=refreshed, resolved=True, changed=changed)


def _same_content(first, second):
    if first is None or second is None or first.size != second.size:
        return False
    first_etag = md5_etag(first.etag)
    second_etag = md5_etag(second.etag)
    return (
        first_etag is not None
        and second_etag is not None
        and first_etag == second_etag
    )
