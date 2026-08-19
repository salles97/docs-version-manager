# Design do doc-version-manager

## Objetivo

Criar uma aplicação corporativa para armazenar e versionar arquivos pequenos,
incluindo IFC e JSON, em repositórios privados do GitHub. A aplicação será a
única intermediária entre o GitHub e os sistemas clientes ou usuários.

Cada condomínio será uma entrega principal e terá um repositório GitHub
próprio. Pacotes de trabalho e seus documentos serão registrados e consultados
por uma API REST.

## Escopo do MVP

- Criar condomínios e seus repositórios privados em uma organização GitHub.
- Registrar pacotes de trabalho.
- Publicar documentos e criar uma versão a cada alteração.
- Listar documentos e seu histórico.
- Baixar qualquer versão sem expor o repositório ou credenciais do GitHub.
- Restaurar uma versão antiga criando uma nova versão.
- Disponibilizar endpoints consumíveis por aplicações e por um HTML simples.
- Executar todo o sistema com Docker Compose.
- Permitir executar o backend localmente, mantendo o PostgreSQL em container.

Não fazem parte do MVP:

- Git LFS, pois os arquivos previstos são pequenos.
- Estrutura definitiva de agrupamento em diretórios dentro dos repositórios.
- Edição colaborativa de arquivos.
- Integração com SSO corporativo.
- Cache de downloads.

## Arquitetura

O sistema terá os seguintes componentes:

1. **API FastAPI**: única porta de entrada para aplicações e usuários.
2. **PostgreSQL**: índice de negócio e controle das operações e versões.
3. **GitHub**: armazenamento dos arquivos e histórico imutável de commits.
4. **Frontend HTML opcional**: cliente independente que utiliza a API.

A API não manterá clones locais. A integração será feita diretamente pelas
APIs do GitHub. Uma GitHub App instalada na organização corporativa terá acesso
somente aos repositórios necessários.

O GitHub será a fonte dos arquivos e do histórico. O PostgreSQL será a fonte
para consultas de negócio e relacionará cada versão funcional ao commit Git
correspondente.

## Organização no GitHub

- Cada condomínio terá um repositório privado.
- A aplicação criará o repositório ao cadastrar o condomínio.
- No MVP, os documentos ficarão na raiz do repositório.
- Cada documento terá um código único dentro do pacote. Seu caminho estável
  seguirá o formato `{pacote_codigo}--{documento_codigo}.{extensao}`, como
  `PACOTE-001--MODELO.ifc`.
- Uma atualização substitui o conteúdo no mesmo caminho por meio de um novo
  commit, preservando todas as versões anteriores.
- A mensagem de commit identificará condomínio, pacote, revisão de origem e
  chave de idempotência.

Branches por pacote não serão usadas. A branch padrão representa a sequência
oficial de versões do condomínio.

## Componentes da API

### Condomínios

Gerencia o cadastro do condomínio, cria o repositório privado e registra sua
identificação no GitHub.

### Pacotes

Registra os pacotes de trabalho pertencentes a um condomínio.

### Documentos

Gerencia os arquivos pertencentes a cada pacote, seus nomes, tipos e caminhos
no repositório.

### Versões

Publica conteúdo, registra commits, lista o histórico, fornece downloads e
restaura versões.

### GitHub Gateway

Isola autenticação, criação de repositórios, commits e leitura de conteúdo.
O restante da aplicação não depende diretamente do cliente HTTP do GitHub.

### Autenticação e autorização

Protege os endpoints e verifica o acesso ao condomínio antes de qualquer
consulta, publicação ou download.

## Modelo de dados

### Condominio

- `id`
- `nome`
- `github_owner`
- `github_repository`
- `status`
- `created_at`

### Pacote

- `id`
- `condominio_id`
- `codigo`
- `descricao`
- `created_at`

### Documento

- `id`
- `pacote_id`
- `codigo`
- `nome`
- `extensao`
- `caminho_git`
- `versao_atual_id`
- `created_at`

### VersaoDocumento

- `id`
- `documento_id`
- `numero`
- `status`: `PENDING`, `AVAILABLE` ou `FAILED`
- `commit_sha`
- `content_sha256`
- `tamanho`
- `source_revision`
- `idempotency_key`
- `criado_por`
- `created_at`
- `failure_reason`

`idempotency_key` será única dentro do escopo de uma publicação. O número da
versão será sequencial por documento.

### Usuario

- `id`
- `email`
- `password_hash`
- `status`
- `created_at`

### CredencialServico

- `id`
- `nome`
- `api_key_hash`
- `status`
- `created_at`

As permissões de usuários e serviços serão relacionadas aos condomínios aos
quais cada identidade pode acessar.

## API do MVP

```text
POST   /auth/token

POST   /condominios
GET    /condominios
GET    /condominios/{id}

POST   /condominios/{id}/pacotes
GET    /condominios/{id}/pacotes

POST   /pacotes/{id}/documentos
GET    /pacotes/{id}/documentos

POST   /documentos/{id}/versoes
GET    /documentos/{id}/versoes
GET    /documentos/{id}/versoes/{versao}
GET    /documentos/{id}/versoes/{versao}/download
POST   /documentos/{id}/versoes/{versao}/restaurar

GET    /health
GET    /ready
```

Os contratos serão documentados automaticamente pelo OpenAPI do FastAPI.

## Fluxo de publicação

1. O cliente envia o arquivo, `sourceRevision` e `idempotencyKey`.
2. A API autentica o cliente e verifica seu acesso ao condomínio.
3. A API valida extensão, tamanho, documento e chave de idempotência.
4. A API calcula o SHA-256 do conteúdo.
5. A API registra a versão como `PENDING`.
6. A API adquire um bloqueio PostgreSQL por condomínio.
7. O GitHub Gateway cria o commit na branch padrão pela Contents API do
   GitHub, adequada a uma publicação de arquivo por requisição.
8. A API registra o `commit_sha`, atualiza a versão atual e marca a operação
   como `AVAILABLE`.
9. A API libera o bloqueio e retorna a versão criada.

Condomínios diferentes poderão publicar em paralelo. Publicações do mesmo
condomínio serão serializadas no MVP para evitar disputas na branch.

## Download privado

O frontend recebe apenas um endpoint da própria aplicação:

```text
GET /documentos/{id}/versoes/{versao}/download
```

A API valida a autorização, busca o conteúdo no commit exato usando a GitHub
App e transmite o arquivo ao cliente por streaming. O conteúdo não precisa ser
carregado integralmente na memória e nenhuma credencial ou URL privada do
GitHub é exposta.

Como os arquivos são pequenos, o salto adicional pela API é aceitável. Cache
temporário poderá ser incluído futuramente se as métricas demonstrarem
necessidade.

## Restauração

Restaurar não apagará nem reescreverá o histórico. A aplicação buscará o
conteúdo da versão selecionada e publicará um novo commit com esse conteúdo.
Esse commit será registrado como a nova versão atual.

## Falhas e reconciliação

GitHub e PostgreSQL não participam da mesma transação. Por isso, uma operação
pode falhar depois que o commit já foi criado.

- Antes do GitHub, a versão existe como `PENDING`.
- Erros confirmados antes do commit resultam em `FAILED`.
- Se a resposta do GitHub for incerta, a versão permanece `PENDING`.
- Uma rotina interna de reconciliação procura o commit pela chave de
  idempotência registrada no corpo da mensagem do commit.
- Se encontrar o commit, registra seu SHA e marca a versão como `AVAILABLE`.
- A rotina executa na inicialização e a cada minuto, protegida por um bloqueio
  PostgreSQL para que apenas uma instância trabalhe por vez.
- Após cinco consultas sem encontrar o commit, marca a versão como `FAILED`.
- Uma repetição com a mesma chave retorna a operação existente e nunca cria
  intencionalmente outro commit.

Falhas do GitHub serão traduzidas em respostas estáveis da API, sem expor
tokens, chaves ou detalhes internos.

## Segurança

- GitHub App no lugar de token pessoal.
- Repositórios privados dentro da organização corporativa.
- Segredos fornecidos por variáveis ou secrets e nunca versionados.
- Credenciais de serviço distintas para as aplicações A e B.
- Autenticação JWT para usuários do HTML no MVP.
- Autorização por condomínio em todos os endpoints.
- Lista configurável de extensões e tamanho máximo.
- Validação de nomes para impedir caminhos arbitrários.
- Logs de auditoria sem conteúdo de arquivo ou credenciais.
- Comunicação HTTPS fora do ambiente local de desenvolvimento.

SSO corporativo poderá substituir o login JWT sem alterar os endpoints de
documentos.

## Execução

### Ambiente completo

`docker compose up --build` executará:

- API FastAPI.
- PostgreSQL.
- Frontend HTML opcional.
- Migrações Alembic.

Na rede Docker, a API usará o hostname `postgres`.

### Desenvolvimento híbrido

O desenvolvedor executará somente o PostgreSQL no Docker:

```text
docker compose up postgres
```

O backend será executado diretamente no Windows com ambiente virtual,
autoreload e debugger. Nesse modo, a conexão usa `localhost`.

Os dois modos compartilham o mesmo código, `pyproject.toml`, migrações e
Dockerfile. Apenas as variáveis de ambiente mudam. O backend local não exige
build de imagem.

## Testes

- Testes unitários para hashes, nomes, versões, permissões e idempotência.
- Testes de integração com PostgreSQL real em container.
- Testes de contrato com respostas simuladas da API do GitHub.
- Testes ponta a ponta em uma organização ou repositório GitHub de testes.
- Testes de uploads concorrentes para o mesmo condomínio.
- Testes de falha antes e depois da criação do commit.
- Testes da rotina de reconciliação.
- Testes de autorização e isolamento entre condomínios.
- Testes de streaming de versões atuais e históricas.
- Testes dos dois modos de configuração.

## Critérios de sucesso do MVP

- Um condomínio pode ser cadastrado e receber um repositório privado.
- Um pacote pode ter um ou mais documentos.
- Cada publicação cria exatamente uma versão funcional e um commit associado.
- Repetir uma requisição não cria versão duplicada.
- Toda versão disponível pode ser baixada sem acesso direto ao GitHub.
- Uma versão histórica pode voltar a ser atual sem alterar commits anteriores.
- O backend funciona no Compose completo e localmente com PostgreSQL em
  container.
