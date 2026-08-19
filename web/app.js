let accessToken = "";

const loginSection = document.querySelector("#login-section");
const workspace = document.querySelector("#workspace");
const loginForm = document.querySelector("#login-form");
const logoutButton = document.querySelector("#logout-button");
const condominiumSelect = document.querySelector("#condominium-select");
const packageSelect = document.querySelector("#package-select");
const documentsBody = document.querySelector("#documents-body");
const versionsList = document.querySelector("#versions-list");
const selectedDocument = document.querySelector("#selected-document");
const status = document.querySelector("#status");

async function api(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (accessToken) {
    headers.set("Authorization", `Bearer ${accessToken}`);
  }

  const response = await fetch(`/api${path}`, { ...options, headers });
  if (!response.ok) {
    let message = "Falha na requisição";
    try {
      const body = await response.json();
      message = body.error?.message || message;
    } catch {
      // A resposta não contém JSON; mantém a mensagem genérica.
    }
    throw new Error(message);
  }
  return response;
}

function setStatus(message, isError = false) {
  status.textContent = message;
  status.classList.toggle("error", isError);
}

function resetSelect(select, placeholder) {
  select.replaceChildren(new Option(placeholder, ""));
}

function renderEmptyDocuments(message) {
  const row = document.createElement("tr");
  const cell = document.createElement("td");
  cell.colSpan = 4;
  cell.className = "empty";
  cell.textContent = message;
  row.append(cell);
  documentsBody.replaceChildren(row);
}

async function loadCondominiums() {
  const response = await api("/condominios");
  const condominiums = await response.json();
  resetSelect(condominiumSelect, "Selecione um condomínio");
  for (const condominium of condominiums) {
    condominiumSelect.add(
      new Option(`${condominium.nome} · ${condominium.status}`, condominium.id),
    );
  }
  setStatus(`${condominiums.length} condomínio(s) disponível(is).`);
}

async function loadPackages(condominiumId) {
  resetSelect(packageSelect, "Selecione um pacote");
  packageSelect.disabled = !condominiumId;
  resetVersions();
  renderEmptyDocuments("Selecione um pacote.");
  if (!condominiumId) {
    return;
  }

  const response = await api(`/condominios/${condominiumId}/pacotes`);
  const packages = await response.json();
  for (const item of packages) {
    packageSelect.add(new Option(`${item.codigo} · ${item.descricao}`, item.id));
  }
  setStatus(`${packages.length} pacote(s) encontrado(s).`);
}

async function loadDocuments(packageId) {
  resetVersions();
  if (!packageId) {
    renderEmptyDocuments("Selecione um pacote.");
    return;
  }

  const response = await api(`/pacotes/${packageId}/documentos`);
  const documents = await response.json();
  if (documents.length === 0) {
    renderEmptyDocuments("Nenhum documento neste pacote.");
    return;
  }

  const rows = documents.map((document) => {
    const row = documentNode("tr");
    row.append(
      documentNode("td", document.codigo),
      documentNode("td", document.nome),
      documentNode("td", document.extensao.toUpperCase()),
    );

    const actionCell = documentNode("td");
    const button = documentNode("button", "Ver versões");
    button.type = "button";
    button.className = "link-button";
    button.addEventListener("click", () => {
      loadVersions(document).catch(showError);
    });
    actionCell.append(button);
    row.append(actionCell);
    return row;
  });
  documentsBody.replaceChildren(...rows);
  setStatus(`${documents.length} documento(s) encontrado(s).`);
}

function documentNode(tagName, text = "") {
  const element = document.createElement(tagName);
  element.textContent = text;
  return element;
}

function resetVersions() {
  selectedDocument.textContent = "Selecione um documento para ver o histórico.";
  versionsList.replaceChildren();
}

async function loadVersions(document) {
  const response = await api(`/documentos/${document.id}/versoes`);
  const versions = await response.json();
  selectedDocument.textContent = `${document.codigo} — ${document.nome}`;

  if (versions.length === 0) {
    versionsList.replaceChildren(
      documentNode("li", "Nenhuma versão publicada."),
    );
    return;
  }

  const items = versions.map((version) => {
    const item = documentNode("li");
    const header = documentNode("div");
    header.className = "version-heading";
    header.append(
      documentNode("strong", `Versão ${version.numero}`),
      documentNode("span", version.status),
    );

    const details = documentNode(
      "p",
      `${formatBytes(version.size)} · ${formatDate(version.createdAt)}`,
    );
    const download = documentNode("button", "Baixar");
    download.type = "button";
    download.disabled = version.status !== "AVAILABLE";
    download.addEventListener("click", () => {
      downloadVersion(document.id, version.numero, document.gitPath).catch(
        showError,
      );
    });
    item.append(header, details, download);
    return item;
  });
  versionsList.replaceChildren(...items);
  setStatus(`${versions.length} versão(ões) encontrada(s).`);
}

function formatBytes(size) {
  if (size < 1024) {
    return `${size} B`;
  }
  return `${(size / 1024).toFixed(1)} KB`;
}

function formatDate(value) {
  return new Intl.DateTimeFormat("pt-BR", {
    dateStyle: "short",
    timeStyle: "short",
  }).format(new Date(value));
}

async function downloadVersion(documentId, versionNumber, filename) {
  const response = await api(
    `/documentos/${documentId}/versoes/${versionNumber}/download`,
  );
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

function showError(error) {
  setStatus(error instanceof Error ? error.message : "Erro inesperado", true);
}

loginForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const data = new FormData(loginForm);
  try {
    const response = await api("/auth/token", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        email: data.get("email"),
        password: data.get("password"),
      }),
    });
    accessToken = (await response.json()).access_token;
    loginForm.reset();
    loginSection.hidden = true;
    workspace.hidden = false;
    logoutButton.hidden = false;
    await loadCondominiums();
  } catch (error) {
    showError(error);
  }
});

logoutButton.addEventListener("click", () => {
  accessToken = "";
  workspace.hidden = true;
  logoutButton.hidden = true;
  loginSection.hidden = false;
  resetSelect(condominiumSelect, "Selecione um condomínio");
  resetSelect(packageSelect, "Selecione um pacote");
  packageSelect.disabled = true;
  renderEmptyDocuments("Selecione um pacote.");
  resetVersions();
  setStatus("");
});

condominiumSelect.addEventListener("change", () => {
  loadPackages(condominiumSelect.value).catch(showError);
});

packageSelect.addEventListener("change", () => {
  loadDocuments(packageSelect.value).catch(showError);
});
