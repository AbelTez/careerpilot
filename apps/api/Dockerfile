FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# No build toolchain is installed on purpose. Every compiled dependency here
# ships a prebuilt manylinux cp312 wheel (psycopg[binary], pydantic-core,
# cryptography, uvloop, httptools, greenlet, ruff, mypy), so apt-installing
# build-essential would download ~88 MB and add ~350 MB to the image to
# compile nothing. If a future dependency genuinely needs to build from
# source, add the toolchain back in a builder stage rather than the runtime.

COPY pyproject.toml ./
RUN pip install --no-cache-dir -e ".[dev]"

COPY . .

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
