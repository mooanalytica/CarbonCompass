# Small, self-contained image. Nothing installs on your host machine.
#
# The base image is pinned by DIGEST, not by tag: `python:3.12-slim` is a moving
# target that has already advanced through several patch releases, so a tag alone
# does not reproduce a build. This digest resolves to python 3.12.14-slim-trixie
# (linux/amd64), captured 2026-08-15.
#
# To move to a newer base deliberately:
#     docker buildx imagetools inspect python:3.12-slim
# and replace the digest below with the reported index digest.
FROM python:3.12-slim@sha256:dd29372629eeba2dd003fd9e9d35a5b8236c44727875a0364254b5127af88e65

WORKDIR /app

# Install the pinned dependency set, verifying every wheel against its hash.
COPY requirements.lock.txt .
RUN pip install --no-cache-dir --require-hashes -r requirements.lock.txt

# copy the rest of the project
COPY . .

EXPOSE 5000
CMD ["python", "app.py"]
