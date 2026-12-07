"""Platform uploaders. Each returns the platform's id for the uploaded video."""


class UploadError(RuntimeError):
    """Upload failed or credentials are missing."""
