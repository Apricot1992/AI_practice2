FROM --platform=linux/amd64 docker.ci.artifacts.walmart.com/wce-docker/ca-roots:latest AS roots
FROM --platform=linux/amd64 docker.ci.artifacts.walmart.com/strati-docker/docker-sonarqube-scanner:latest AS sonar
FROM --platform=linux/amd64 docker.ci.artifacts.walmart.com/hub-docker-release-remote/python:3.10-bullseye

# Switch to root to modify /etc/ssl
USER root

# Install Debian CA certificates package so /etc/ssl/certs/ca-certificates.crt exists
RUN apt-get update && apt-get install -y ca-certificates && rm -rf /var/lib/apt/lists/*

# Copy CA certs from the 'roots' stage
COPY --from=roots /usr/local/share/ca-certificates /usr/local/share/ca-certificates
COPY --from=roots /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt

# Remove (if it exists) and symlink the Debian CA bundle at /etc/ssl/cert.pem
RUN rm -f /etc/ssl/cert.pem && ln -s /etc/ssl/certs/ca-certificates.crt /etc/ssl/cert.pem

# Now install apt packages
RUN echo "deb [trusted=yes] http://ark-repos.wal-mart.com/ark/apt/published/debian/10.0/direct/soe/noenv/os/ buster main" > /etc/apt/sources.list \
 && echo "deb [trusted=yes] http://ark-repos.wal-mart.com/ark/apt/published/debian/10.0/direct/soe/noenv/updates/ buster-updates main" >> /etc/apt/sources.list \
 && echo "deb [trusted=yes] http://ark-repos.wal-mart.com/ark/apt/published/debian/10.0/direct/soe/noenv/security/ buster-updates main" >> /etc/apt/sources.list \
 && echo "deb [trusted=yes] http://ark-repos.wal-mart.com/ark/apt/published/debian/10.0/direct/soe/noenv/third-party/ buster main" >> /etc/apt/sources.list \
 && echo "deb [trusted=yes] http://ark-repos.wal-mart.com/ark/apt/published/debian/10.0/direct/soe/noenv/wm-apps/ buster main" >> /etc/apt/sources.list \
 && export DEBIAN_FRONTEND=noninteractive \
 && apt-get update \
 && apt-get upgrade -y \
 && apt-get install -y unzip curl \
 && apt-get clean \
 && rm -rf /var/lib/apt/lists/*

# Copy pip config and install Python dependencies
COPY docker_source/pip.conf /etc/pip.conf
COPY requirements.txt /tmp/requirements.txt
RUN pip install --upgrade pip \
 && pip install --upgrade -r /tmp/requirements.txt \
 && pip list

# Create a non-root user for the application
RUN adduser --system --uid 10000 --group --shell /sbin/nologin --home /app mcpserver

# Copy application code as that user
COPY --chown=mcpserver:mcpserver . /app
RUN chown -R mcpserver:mcpserver /app

USER 10000

# Configure environment variables
ENV WEB_CONCURRENCY=1 \
 REQUESTS_CA_BUNDLE="/etc/ssl/certs/ca-certificates.crt" \
 SSL_CERT_FILE="/etc/ssl/certs/ca-certificates.crt" \
 SECRET_STORE_PATH="~/vault/" \
 WORKING_DIR="/tmp"

WORKDIR /app

# Prepare Sonar scanner (copied earlier as root)
ENV PATH=/app/sonar_home/bin:$PATH
COPY --chown=mcpserver:mcpserver --from=sonar /root/sonar_home/ /app/sonar_home/

# Optional Sonar scan (runs as non-root)
ARG JOB_NAME
ARG JOB_URL
ARG JENKINS_URL
ARG LOOPER_RUN_ID
ARG GITHUB_REPO_GIT_URL
ARG GITHUB_BRANCH_NAME
ARG LOOPER_JOB_TYPE

RUN sonar-scanner \
 -Dsonar.branch.name=${GITHUB_BRANCH_NAME} \
 -Dproject.settings=./sonar-project.properties \
 -Dsonar.scanner.metadataFilePath=/tmp/report-task.txt \
 || (echo "Sonar-scanner failed"; cat /tmp/report-task.txt; exit 1) \
 && echo "jobName=${JOB_NAME} jobUrl=${JOB_URL} instanceUrl=${JENKINS_URL} buildUUID=${LOOPER_RUN_ID} gitUrl=${GITHUB_REPO_GIT_URL} gitBranch=${GITHUB_BRANCH_NAME} jobType=${LOOPER_JOB_TYPE}" \
 && curl -k --location 'https://sonarlooperproducer.walmart.com/looper-sonar-results' \
 --form sonarResultsFile=@/tmp/report-task.txt \
 --form jobName="${JOB_NAME}" \
 --form jobUrl="${JOB_URL}" \
 --form instanceUrl="${JENKINS_URL}" \
 --form buildUUID="${LOOPER_RUN_ID}" \
 --form gitUrl="${GITHUB_REPO_GIT_URL}" \
 --form gitBranch="${GITHUB_BRANCH_NAME}" \
 --form jobType="${LOOPER_JOB_TYPE}" \
 && rm -rf /app/.sonar /app/sonar_home /app/sonar-project.properties /tmp/report-task.txt;

EXPOSE 8080

CMD ["python3", "main.py"]