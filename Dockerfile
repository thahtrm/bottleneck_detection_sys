# syntax=docker/dockerfile:1

FROM node:22-alpine AS frontend

WORKDIR /src
COPY webapp/frontend/package.json webapp/frontend/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm \
    npm ci
COPY webapp/frontend/ ./
RUN npm run build

FROM python:3.13-slim-bookworm

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install third-party Python dependencies in a separate layer cached by pyproject.toml only,
# so editing source files under src/ or webapp/backend/erw/ never re-downloads PyTorch/CUDA.
COPY pyproject.toml ./
COPY webapp/backend/pyproject.toml webapp/backend/pyproject.toml

# The daily batch scores on the GPU. The CUDA build must not exceed the host driver's CUDA version.
# For a CPU-only host, build with TORCH_INDEX=cpu.
ARG TORCH_INDEX=cu132
RUN --mount=type=cache,target=/root/.cache/pip \
    python -c "import tomllib, pathlib; \
deps = tomllib.loads(pathlib.Path('pyproject.toml').read_text())['project']['dependencies'] + \
       tomllib.loads(pathlib.Path('webapp/backend/pyproject.toml').read_text())['project']['dependencies']; \
deps = [d for d in deps if not d.strip().startswith('early-risk-detection')]; \
pathlib.Path('/tmp/requirements.txt').write_text('\n'.join(deps) + '\n')" \
    && pip install --upgrade pip "hatchling>=1.27" \
    && pip install \
        --index-url https://download.pytorch.org/whl/${TORCH_INDEX} \
        --extra-index-url https://pypi.org/simple \
        -r /tmp/requirements.txt \
    && rm -f /tmp/requirements.txt

# Copy source code and install local packages without re-resolving dependencies (~1s).
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install editables
COPY README.md LICENSE NOTICE ./
COPY src ./src
COPY webapp/backend/erw webapp/backend/erw
RUN pip install --no-cache-dir --no-deps --no-build-isolation \
        -e /app \
        -e /app/webapp/backend

COPY --from=frontend /src/dist /app/webapp/frontend/dist

WORKDIR /app/webapp/backend
EXPOSE 8000
CMD ["python", "-m", "erw.main"]
