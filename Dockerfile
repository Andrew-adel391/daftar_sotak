FROM odoo:19.0

USER root

COPY requirements.txt /tmp/daftar_requirements.txt
RUN pip3 install --no-cache-dir --break-system-packages -r /tmp/daftar_requirements.txt \
    && rm -f /tmp/daftar_requirements.txt

USER odoo
