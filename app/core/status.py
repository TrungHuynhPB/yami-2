"""Status values stored on sessions and assets."""


class SessionStatus:
    CREATED = "created"
    PARSING = "parsing"
    PROCESSING = "processing"
    GROUPING = "grouping"
    READY = "ready"
    FAILED = "failed"
    EXPIRED = "expired"


OPEN_SESSION_STATUSES = (
    SessionStatus.CREATED,
    SessionStatus.PARSING,
    SessionStatus.PROCESSING,
    SessionStatus.GROUPING,
)


class RetrievalStatus:
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    OK = "OK"
    BLOCKED = "BLOCKED"
    NOT_FOUND = "NOT_FOUND"
    TIMEOUT = "TIMEOUT"
    UNSUPPORTED = "UNSUPPORTED"
    FAILED = "FAILED"


FAILURE_STATUSES = (
    RetrievalStatus.BLOCKED,
    RetrievalStatus.NOT_FOUND,
    RetrievalStatus.TIMEOUT,
    RetrievalStatus.UNSUPPORTED,
    RetrievalStatus.FAILED,
)

TERMINAL_STATUSES = (RetrievalStatus.OK, *FAILURE_STATUSES)


class AssignmentSource:
    NONE = "none"
    AUTO = "auto"
    MANUAL = "manual"
