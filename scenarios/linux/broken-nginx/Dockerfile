# Scenario: "Fix the Broken Nginx Server"
# Difficulty: Easy
# The nginx config has a typo that prevents it from starting.

FROM rockylinux:9

RUN dnf install -y nginx vim-minimal nano less procps-ng python3 iproute net-tools && \
    dnf clean all

# Install systemctl replacement for Docker containers
COPY systemctl.py /usr/local/bin/systemctl
COPY service.sh /usr/local/bin/service
RUN chmod +x /usr/local/bin/systemctl /usr/local/bin/service

# Create validation directory
RUN mkdir -p /opt/fixitlab

# Copy the validation script into the container
COPY check.sh /opt/fixitlab/check.sh
RUN chmod +x /opt/fixitlab/check.sh

# Create a simple index page
RUN mkdir -p /var/www/html && echo '<html><body><h1>FixitLab Works!</h1></body></html>' > /var/www/html/index.html

# Break nginx: introduce a typo in the config
# This MUST be after the index page creation and LAST before CMD
RUN printf 'user nginx;\nworker_processes auto;\nevents {}\nhttp {\n    include /etc/nginx/conf.d/*.conf;\n}\n' > /etc/nginx/nginx.conf
RUN printf 'server {\n    listn 80;\n    server_name localhost;\n    root /var/www/html;\n}\n' > /etc/nginx/conf.d/default.conf

# Drop to a shell (user connects to this container)
CMD ["/bin/bash"]
