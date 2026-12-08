# Negocia AI

Ambiente com Python 3.11.1, Django 5.2 LTS e Django REST Framework, gerenciado pelo uv.

## Instalação

Com o uv e o Python 3.11.1 instalados, execute na raiz do projeto:

```powershell
uv sync --locked
```

O ambiente virtual é criado em `.venv`. Execute comandos com `uv run`, sem precisar ativar o ambiente:

```powershell
uv run python --version
uv run python -m django --version
```

As dependências são definidas no `pyproject.toml`, e suas versões exatas estão no `uv.lock`. Mantenha ambos no Git, junto com `.python-version`.

Para adicionar uma dependência:

```powershell
uv add nome-do-pacote
```

O `requirements.txt` é uma exportação para compatibilidade. Após alterar dependências, atualize-o:

```powershell
uv export --format requirements-txt --no-hashes --output-file requirements.txt
```

A estrutura da aplicação Django ainda não foi criada.
