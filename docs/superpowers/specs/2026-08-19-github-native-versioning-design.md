# Design: versionamento nativo no GitHub

Este spec substitui `docs/superpowers/specs/2026-08-18-doc-version-manager-design.md`
para o recorte atual. Condomínio, PostgreSQL, cadastro de pacote, restore,
delete e criação de repositório saem do MVP.

## Objetivo

A aplicação é um gateway HTTP de versionamento de documentos. Um único
repositório GitHub privado, configurado por ambiente, é a única persistência.
Pastas são pacotes reutilizáveis por qualquer módulo autenticado. Cada
publicação de um arquivo gera um commit e uma tag `vN` daquele arquivo.

## Escopo do MVP

- Autenticar qualquer acesso com uma API key de ambiente.
- Listar pacotes (pastas na raiz do repositório).
- Listar arquivos de um pacote.
- Publicar arquivo (create ou update) com nome e e-mail do autor do commit.
- Numerar versões automaticamente (`v1`, `v2`, `v3`…) a partir das tags.
- Listar versões de um arquivo e baixar qualquer versão.
- Health check e readiness contra o GitHub.
- Rodar a API com Docker Compose, sem banco.

Não fazem parte deste recorte:

- PostgreSQL, Alembic, usuários, JWT de login, permissão por recurso.
- Entidade condomínio e criação de repositório pela API.
- Restore, delete, clone Git local, Git LFS, HTML de operação.
- Idempotência por chave de cliente e rotina de reconciliação em banco.

## Arquitetura

1. **API FastAPI** — única porta de entrada.
2. **GitHub App** — única credencial para o GitHub; o cliente nunca vê token
   nem URL privada.
3. **Um repositório privado** — `GITHUB_ORG` + `GITHUB_REPOSITORY` no `.env`.
4. **Commits e tags** — índice de versões. Não há índice local.

Não há clone local. Integração pela API REST do GitHub (Contents API para
arquivo, Git refs para tags). Um processo da API usa um `asyncio.Lock` nas
publicações para reduzir 409 na branch; retries cobrem corrida entre
réplicas ou entre arquivos diferentes no mesmo repo.

`GET /health` não depende de nada. `GET /ready` consulta o repositório no
GitHub. Ambos são públicos (probes).

## Organização no GitHub

```text
PAC-001/
  modelo.ifc
  memorial.pdf
PAC-002/
  planilha.xlsx
```

- Caminho estável: `{pacote}/{arquivo}`.
- Atualizar é um novo commit no mesmo caminho.
- O primeiro upload cria a pasta. Não há `POST /pacotes`.
- Código do pacote é normalizado para maiúsculas (`pac-001` → `PAC-001`).
- Nome do arquivo vem do `filename` do upload; caracteres inseguros e
  traversal são rejeitados.
- Extensões e tamanho máximo vêm do ambiente. Padrão:
  `ifc,json,pdf,txt,doc,docx,xls,xlsx` e 10 MiB.

Tags, uma por versão, geradas pela API:

```text
PAC-001/modelo.ifc/v1
PAC-001/modelo.ifc/v2
PAC-002/planilha.xlsx/v1
```

Listar versões = refs que começam com `{pacote}/{arquivo}/`. O próximo número
é o maior `vN` daquele prefixo + 1. O cliente não envia código de versão.

A tag aponta para o commit daquela publicação. Download lê apenas o caminho
do arquivo na ref da tag.

## Componentes

- **Auth** — header `X-Api-Key` comparado com `API_KEY` (comparação em tempo
  constante). Quem tem a chave acessa todos os pacotes e arquivos.
- **Pacotes e arquivos** — sem cadastro. Listar pacotes = pastas na raiz.
  Listar arquivos = entradas `file` da pasta. Pasta inexistente → 404.
- **Publicação** — multipart com o arquivo, `authorName` e `authorEmail`.
  O commit no GitHub usa esse autor.
- **Versões** — cria a tag, lista tags, devolve metadados, faz streaming do
  conteúdo na ref da tag.
- **GitHub Gateway** — único módulo que chama o GitHub.

## API

```text
GET    /packages
GET    /packages/{code}/files
POST   /packages/{code}/files
GET    /packages/{code}/files/{name}/versions
GET    /packages/{code}/files/{name}/versions/{version}
GET    /packages/{code}/files/{name}/versions/{version}/download

GET    /health
GET    /ready
```

`POST` is an upsert. `{version}` is `v1`, `v2`, etc. JSON keys are English
(`code`, `name`, `version`, `commitSha`, `path`). Multipart fields are
`file`, `authorName`, `authorEmail`.

Contratos no OpenAPI do FastAPI. Endpoints de negócio exigem `X-Api-Key`.

## Fluxo de publicação

1. Cliente envia multipart: `file`, `authorName`, `authorEmail`.
2. API valida a chave, o código do pacote, o nome do arquivo, a extensão,
   o tamanho, o autor e o e-mail.
3. Com o lock de publicação, lista tags do prefixo `{pacote}/{arquivo}/` e
   calcula `vN`.
4. Grava o arquivo pela Contents API (sem `sha` se for novo; com `sha`
   atual se já existir). Autor e committer são o nome/e-mail informados.
5. Cria a ref `refs/tags/{pacote}/{arquivo}/vN` apontando para o commit.
6. Se a tag já existir para outro commit, incrementa `N` e tenta de novo.
   Se a tag já existir para o mesmo SHA, devolve essa versão.
7. Se o PUT retornar 409, relê o arquivo e tenta de novo (até 5 tentativas).
8. Só responde sucesso depois da tag criada.

Mensagem de commit:

```text
Publish {pacote}/{arquivo} {versao}

Author: {authorName} <{authorEmail}>
```

## Falhas

- Validação (extensão, tamanho, nome, autor) → 422, sem chamar o GitHub.
- API key ausente ou inválida → 401.
- Pacote ou arquivo ou versão inexistente → 404.
- GitHub 401/403 de configuração → 502 estável, sem vazar detalhes.
- GitHub 5xx ou timeout após o commit e antes da tag → 503. O commit pode
  existir sem tag. A próxima publicação bem-sucedida cria a próxima tag
  visível; commits órfãos permanecem no Git e não aparecem na listagem de
  versões. A API tenta criar a tag de novo no mesmo request antes de falhar.
- Não há tabela `PENDING` nem worker de reconciliação.

## Segurança

- GitHub App; repositório privado na organização.
- Uma API key em variável/secret. Comparação em tempo constante.
- Segredos nunca versionados.
- Validação de nomes impede caminho arbitrário.
- Lista configurável de extensões e tamanho máximo.
- Logs sem conteúdo de arquivo, sem API key e sem private key.
- HTTPS fora do ambiente local.

## Execução

`docker compose up --build` sobe só a API (e healthcheck em `/ready`).

Desenvolvimento local no Windows:

```text
uv sync
uv run fastapi dev src/doc_version_manager/main.py
```

Não há PostgreSQL. Os dois modos compartilham o mesmo código, `pyproject.toml`
e Dockerfile.

## Testes

- Unitários: nomes, tags, próximo `vN`, API key, cliente GitHub (respx).
- Integração da API com gateway GitHub falso em memória: publish, listagens,
  download, 401, 422, corrida de tag, 409 seguido de retry.
- Contrato de Compose/Dockerfile/README sem Postgres.
- Sem testes que exijam PostgreSQL.

## Critérios de sucesso

- Sem PostgreSQL no Compose nem nas dependências de runtime.
- Publicar `PAC-001/modelo.ifc` duas vezes gera `v1` e `v2`, dois commits e
  duas tags.
- Listar versões devolve essas tags; o download de `v1` devolve o primeiro
  conteúdo.
- Módulos diferentes, com a mesma API key, reutilizam o mesmo pacote.
- Autor informado aparece no payload de commit enviado ao GitHub.
- Requisição sem API key é rejeitada, inclusive em listagens.
