# AUSSI — image de production (aucun service externe requis ; LLM optionnel via variables d'environnement)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    AUSSI_HOME=/data/aussi AUSSI_FILES=/data/fichiers AUSSI_LLM=auto

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY aussi/ aussi/
COPY connaissances/ connaissances/
COPY donnees/ /data/
COPY README.md RAPPORT.md RAPPORT_TP2.md RAPPORT_PROJET.md ./

# utilisateur non privilégié + MLP pré-entraîné dans l'image (démarrage instantané)
RUN useradd --create-home aussi && mkdir -p /data/aussi && chown -R aussi /data
USER aussi
RUN python -m aussi entrainer-nlu

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health')"
CMD ["python", "-c", "from aussi.web.server import serve; serve(host='0.0.0.0', port=8000, open_browser=False)"]
