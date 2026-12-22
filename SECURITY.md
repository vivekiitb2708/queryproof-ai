# Security scope (research prototype)

Use only the provided synthetic database fixtures, locally. There is no production security guarantee or public deployment support. SQL access is constrained by a SQLite authorizer, read-only flag and known resources, with cooperative VM and data limits. CLI/API subprocess execution adds a parent wall-clock timeout; Linux workers attempt address-space, CPU and core-dump limits. Python-library calls execute in the caller's process. Subprocesses are not privilege-restricted or OS-containerized and may inherit ordinary environment and filesystem access. Do not send secrets, untrusted customer data, real database credentials or expose the HTTP service publicly.

If a defect is found, describe the reproduction and impact without private data. The project's GitHub issue tracker is suitable for non-sensitive bugs. Avoid posting exploitation details involving real systems or personal data.
