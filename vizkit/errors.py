"""Exception types. Every VizError reaches the user as one line on stderr and exit code 1."""

from __future__ import annotations


class VizError(Exception):
    """Base class: a usage error, a validation error or a refused action (exit code 1)."""

    exit_code = 1


class UsageError(VizError):
    """The command line is wrong."""


class ValidationError(VizError):
    """A file does not satisfy its schema or its semantic checks. The message names file, item id and field."""


class RegistryError(VizError):
    """A form, expectation kind or extractor is unknown or registered twice."""


class SpecError(ValidationError):
    """A specification (significance rule, expectation spec, reader spec) is malformed."""


class ExprError(VizError):
    """A safe expression is forbidden, malformed or failed at evaluation."""


class FormError(VizError):
    """A value is invalid for its form, or two values of a form cannot be compared."""


class ReaderError(VizError):
    """A value could not be read from the products (missing file, bad column, failed extractor)."""


class NonFiniteError(ReaderError):
    """An extracted value has NaN or infinite entries (a failing check of the build)."""


class ProductError(ReaderError):
    """A data product is missing, malformed, ambiguous or breaks its expected properties."""


class SealedError(ProductError):
    """A sealed product (C37) was asked to be opened before the step that seals it has closed: nothing is read, hashed, counted or drawn."""


class SnapshotError(VizError):
    """A snapshot is missing, malformed or altered after its iteration closed."""


class SnapshotMissing(SnapshotError):
    """An iteration has no snapshot: it was never built, or (if it is closed) the file was deleted."""


class SnapshotAltered(SnapshotError):
    """A closed iteration's snapshot no longer has the sha256 recorded when it closed."""


class SidecarError(SnapshotError, FormError):
    """A sample's sidecar file is missing or no longer matches the hash in its snapshot (an integrity problem, never a
    mere incompatibility of forms)."""


class Refused(VizError):
    """The action is refused (for example: closing an iteration that was never built)."""


class EngineGap(VizError):
    """The verdict table does not cover this case. It is reported as a defect of viz, never papered over."""
