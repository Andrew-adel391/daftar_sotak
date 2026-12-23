FROM odoo:19.0

USER root

COPY requirements.txt /tmp/daftar_requirements.txt

# Pre-install packages that upgrade Debian apt-managed dist-packages on Ubuntu 24.04
# (which lack pip RECORD files) into /usr/local without uninstalling system packages
# or overriding Odoo's own Debian-managed lxml/cryptography.
RUN pip3 install --no-cache-dir --break-system-packages --ignore-installed --no-deps \
        "typing-extensions>=4.14.0" "idna>=3.7" "requests>=2.32.0" "distro>=1.7.0" \
    && pip3 install --no-cache-dir --break-system-packages -r /tmp/daftar_requirements.txt \
    && python3 -c "import google.genai, pydantic, pypdf, docx, numpy, requests" \
    && rm -f /tmp/daftar_requirements.txt

USER odoo
