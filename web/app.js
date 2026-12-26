"use strict";

const $ = (id) => document.getElementById(id);
const brl = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" });
const dataHora = new Intl.DateTimeFormat("pt-BR", { dateStyle: "short", timeStyle: "short" });
const ROTULO_GRUPO = { perifericos: "Periféricos", hardware: "Hardware", monitores: "Monitores", notebooks: "Notebooks" };
const rotuloCategoria = (c) => { const t = String(c).replace(/-/g, " "); return t.charAt(0).toUpperCase() + t.slice(1); };
const CORES = { Pichau: "#9b5cff", Kabum: "#ff8a3d", Terabyte: "#3dd6ff" };
const CORES_EXTRA = ["#37d67a", "#ffd24d", "#ff5d73", "#5b8cff"];

const estado = { reqProdutos: 0, reqRanking: 0, ranking: "baratos", abortProdutos: null, pagina: 1, porPagina: 25, lojas: [], total: 0, busca: "", loja: "", categoria: "", grupo: "", categorias: [], ordem: "menor_preco", grafico: null };

// ---------- utilidades ----------
function urlSegura(u) {
  return typeof u === "string" && /^https?:\/\//i.test(u) ? u : null;
}

async function api(caminho, params = {}, opcoes = {}) {
  const url = new URL(caminho, window.location.origin);
  Object.entries(params).forEach(([k, v]) => { if (v !== "" && v != null) url.searchParams.set(k, v); });
  const r = await fetch(url, { signal: opcoes.signal });
  if (!r.ok) throw new Error(`${caminho} → HTTP ${r.status}`);
  return r.json();
}

function el(tag, props = {}, ...filhos) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") n.className = v;
    else if (k === "text") n.textContent = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) n.setAttribute(k, v);
  }
  filhos.flat().forEach((f) => n.append(f instanceof Node ? f : document.createTextNode(f)));
  return n;
}

function tempoRelativo(iso) {
  if (!iso) return "—";
  const min = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (min < 1) return "agora mesmo";
  if (min < 60) return `há ${min} min`;
  const h = Math.round(min / 60);
  if (h < 24) return `há ${h} h`;
  const d = Math.round(h / 24);
  return `há ${d} dia${d > 1 ? "s" : ""}`;
}

const debounce = (fn, ms = 300) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };
const corLoja = (nome, i = 0) => CORES[nome] || CORES_EXTRA[i % CORES_EXTRA.length];
const dot = (loja) => el("span", { class: "loja-dot", "data-loja": loja });

// ---------- KPIs ----------
async function carregarKpis() {
  const k = await api("/api/kpis");
  $("kpi-produtos").textContent = k.total_produtos.toLocaleString("pt-BR");
  $("kpi-produtos-sub").textContent = `${k.total_coletas.toLocaleString("pt-BR")} preços coletados no total`;
  $("kpi-lojas").textContent = k.total_lojas;
  $("kpi-lojas-sub").textContent = estado.lojas.filter((l) => l.produtos > 0).map((l) => l.nome).join(" · ");
  $("kpi-coleta").textContent = tempoRelativo(k.ultima_coleta);
  $("kpi-coleta-sub").textContent = k.ultima_coleta ? dataHora.format(new Date(k.ultima_coleta)) : "sem coletas";
  const q = k.maior_queda_7d;
  if (q) {
    $("kpi-queda").textContent = `−${q.queda_pct.toLocaleString("pt-BR")}%`;
    $("kpi-queda-sub").textContent = `${q.nome.slice(0, 48)} · ${q.loja} (${brl.format(q.preco_inicial)} → ${brl.format(q.preco_final)})`;
  } else {
    $("kpi-queda").textContent = "—";
    $("kpi-queda-sub").textContent = "Aguardando 2+ dias de histórico";
  }
}

// ---------- filtros ----------
async function carregarFiltros() {
  const [lojas, cats] = await Promise.all([api("/api/lojas"), api("/api/categorias")]);
  estado.lojas = lojas;
  const sl = $("filtro-loja");
  lojas.filter((l) => l.produtos > 0).forEach((l) => sl.append(el("option", { value: l.nome, text: `${l.nome} (${l.produtos})` })));
  estado.categorias = cats;
  montarSelectCategoria();
  montarCabecalho();
}

// <select> de categoria com <optgroup> por grupo; respeita o grupo ativo
function montarSelectCategoria() {
  const sc = $("filtro-categoria");
  const visiveis = estado.categorias.filter((c) => !estado.grupo || c.grupo === estado.grupo);
  if (estado.categoria && !visiveis.some((c) => c.categoria === estado.categoria)) estado.categoria = "";
  const grupos = new Map();
  visiveis.forEach((c) => {
    const chave = c.grupo || "outros";
    if (!grupos.has(chave)) grupos.set(chave, []);
    grupos.get(chave).push(c);
  });
  const opcoes = [el("option", { value: "", text: "Todas as categorias" })];
  grupos.forEach((itens, chave) => opcoes.push(el("optgroup", { label: ROTULO_GRUPO[chave] || "Outros" },
    ...itens.map((c) => el("option", { value: c.categoria, text: `${rotuloCategoria(c.categoria)} (${c.produtos})` })))));
  sc.replaceChildren(...opcoes);
  sc.value = estado.categoria;
}

// alterna classe e aria-pressed das abas de um grupo de botoes
function marcarAba(seletor, ehAtiva) {
  document.querySelectorAll(`${seletor} .aba`).forEach((b) => {
    const ativa = ehAtiva(b);
    b.classList.toggle("ativo", ativa);
    b.setAttribute("aria-pressed", String(ativa));
  });
}

function selecionarRanking(ordem) {
  estado.ranking = ordem;
  marcarAba("#filtro-ranking", (b) => b.dataset.ordem === ordem);
  carregarRanking();
}

function selecionarGrupo(grupo) {
  estado.grupo = grupo;
  marcarAba("#filtro-grupo", (b) => b.dataset.grupo === grupo);
  montarSelectCategoria();
  estado.pagina = 1;
  carregarProdutos();
  carregarRanking();
}

function montarCabecalho() {
  const tr = $("cabecalho");
  tr.replaceChildren(
    el("th", { class: `sort ${estado.ordem === "nome" ? "ativo" : ""}`, text: "Produto", onclick: () => ordenar("nome") }),
    ...estado.lojas.filter((l) => l.produtos > 0).map((l) => el("th", { class: "num" }, dot(l.nome), l.nome)),
    el("th", { class: `sort ${["menor_preco", "maior_preco"].includes(estado.ordem) ? "ativo" : ""}`, onclick: () => ordenar(estado.ordem === "menor_preco" ? "maior_preco" : "menor_preco") },
      `Menor preço ${estado.ordem === "menor_preco" ? "▲" : estado.ordem === "maior_preco" ? "▼" : ""}`),
    el("th", { text: "" }),
  );
}

function ordenar(ordem) { estado.ordem = ordem; $("ordem").value = ordem; estado.pagina = 1; montarCabecalho(); carregarProdutos(); }

// ---------- tabela de produtos ----------
function celulaPreco(oferta) {
  if (!oferta) return el("td", { class: "num" }, el("span", { class: "sem", text: "—" }));
  const classes = ["preco"];
  if (oferta.menor_preco) classes.push("melhor");
  if (oferta.desatualizado) classes.push("velho");
  const conteudo = [brl.format(oferta.preco)];
  if (oferta.disponivel === false) conteudo.push(el("span", { class: "tag", text: "indisp." }));
  else if (oferta.desatualizado) conteudo.push(el("span", { class: "tag", text: "antigo" }));
  if (oferta.preco_original) conteudo.push(el("small", { text: brl.format(oferta.preco_original) }));
  const preco = el("div", { class: classes.join(" "), title: `Coletado em ${dataHora.format(new Date(oferta.data_pesquisa))}` }, ...conteudo);
  const href = urlSegura(oferta.url);
  return el("td", { class: "num" }, href ? el("a", { href, target: "_blank", rel: "noopener noreferrer", style: "color:inherit;text-decoration:none" }, preco) : preco);
}

function linhaProduto(p, colunasLojas) {
  const porLoja = Object.fromEntries(p.lojas.map((o) => [o.loja, o]));
  const melhor = p.lojas.find((o) => o.menor_preco);
  const destaque = el("div", { class: "destaque" },
    el("span", { class: "valor", text: brl.format(p.menor_preco) }),
    el("span", { class: "loja" }, dot(p.loja_menor_preco), p.loja_menor_preco),
  );
  if (p.comparavel) {
    destaque.append(el("span", { class: "selo", text: "★ menor preço" }));
    if (p.economia_pct) destaque.append(el("span", { class: "eco", text: `economize até ${p.economia_pct.toLocaleString("pt-BR")}%` }));
  }
  const hrefNome = urlSegura(melhor?.url);
  const nome = hrefNome ? el("a", { href: hrefNome, target: "_blank", rel: "noopener noreferrer", text: p.nome }) : el("span", { class: "nome", text: p.nome });
  return el("tr", {},
    el("td", { class: "produto" }, nome, el("div", { class: "chips" }, p.marca ? el("span", { class: "chip", text: p.marca }) : "", el("span", { class: "chip", text: rotuloCategoria(p.categoria) }))),
    ...colunasLojas.map((l) => celulaPreco(porLoja[l.nome])),
    el("td", {}, destaque),
    el("td", {}, el("button", { class: "btn ghost", title: "Ver linha do tempo de preços", onclick: () => abrirHistorico(p), text: "📈 Histórico" })),
  );
}

async function carregarProdutos() {
  const corpo = $("corpo");
  // descarta respostas antigas: cancela a requisicao anterior e confere o contador
  estado.abortProdutos?.abort();
  const controle = new AbortController();
  estado.abortProdutos = controle;
  const minhaReq = ++estado.reqProdutos;
  corpo.style.opacity = ".5";
  try {
    const r = await api("/api/produtos", { q: estado.busca, loja: estado.loja, categoria: estado.categoria, grupo: estado.grupo, ordem: estado.ordem, page: estado.pagina, por_pagina: estado.porPagina }, { signal: controle.signal });
    if (minhaReq !== estado.reqProdutos) return;
    estado.total = r.total;
    const colunas = estado.lojas.filter((l) => l.produtos > 0);
    corpo.replaceChildren(...r.itens.map((p) => linhaProduto(p, colunas)));
    $("vazio").hidden = r.itens.length > 0;
    $("total-produtos").textContent = `${r.total.toLocaleString("pt-BR")} resultado${r.total === 1 ? "" : "s"}`;
    const paginas = Math.max(1, Math.ceil(r.total / r.por_pagina));
    $("pagina-info").textContent = `Página ${r.pagina} de ${paginas}`;
    $("anterior").disabled = r.pagina <= 1;
    $("proxima").disabled = r.pagina >= paginas;
  } catch (e) {
    if (e.name === "AbortError" || minhaReq !== estado.reqProdutos) return;
    corpo.replaceChildren(el("tr", {}, el("td", { colspan: 8, class: "vazio", text: `Erro ao carregar produtos: ${e.message}` })));
  } finally { if (minhaReq === estado.reqProdutos) corpo.style.opacity = "1"; }
}

// ---------- ranking ----------
async function carregarRanking() {
  const caros = estado.ranking === "caros";
  const minhaReq = ++estado.reqRanking;
  const alvo = $("ranking");
  try {
    const bruto = await api(caros ? "/api/maiores-precos" : "/api/menores-precos", { categoria: estado.categoria, grupo: estado.grupo, limite: 5 });
    if (minhaReq !== estado.reqRanking) return; // resposta obsoleta
    $("t-ranking").textContent = caros ? "Maiores preços por categoria" : "Menores preços por categoria";
    const dados = bruto.filter((c) => c.itens.length > 0); // categorias sem preco recente nao aparecem
    if (!dados.length) { alvo.replaceChildren(el("p", { class: "vazio", text: "Sem preços recentes." })); return; }
    const blocos = [];
    let grupoAtual = null;
    dados.forEach((c) => {
      if (c.grupo !== grupoAtual) {
        grupoAtual = c.grupo;
        blocos.push(el("h4", { class: "rank-grupo", text: ROTULO_GRUPO[c.grupo] || "Outros" }));
      }
      blocos.push(el("div", { class: "rank-cat" },
        el("h3", { text: rotuloCategoria(c.categoria) }),
        ...c.itens.map((i, idx) => el("div", { class: "rank-item", title: "Abrir histórico", onclick: () => abrirHistorico({ id: i.id, nome: i.nome, lojas: [] }) },
          el("span", { class: "rank-pos", text: idx + 1 }),
          el("span", { class: "rank-nome" }, i.nome, el("span", { class: "rank-loja" }, dot(i.loja), i.loja)),
          el("span", { class: "rank-preco", text: brl.format(i.preco) }),
        )),
      ));
    });
    alvo.replaceChildren(...blocos);
  } catch (e) {
    if (minhaReq !== estado.reqRanking) return;
    console.error(e);
    alvo.replaceChildren(el("p", { class: "vazio", text: "Não foi possível carregar o ranking." }));
  }
}

// ---------- execuções ----------
async function carregarExecucoes() {
  const dados = await api("/api/execucoes", { limite: 15 });
  $("execucoes").replaceChildren(...dados.map((e) => el("tr", {},
    el("td", { text: dataHora.format(new Date(e.iniciado_em)) }),
    el("td", {}, dot(e.loja), e.loja),
    el("td", { text: e.categoria }),
    el("td", { class: "num", text: e.itens_coletados ?? "—" }),
    el("td", { class: "num", text: e.duracao_s != null ? `${e.duracao_s}s` : "—" }),
    el("td", {}, el("span", { class: `status ${e.status}`, text: e.status })),
    el("td", { class: "detalhe", title: e.mensagem_erro || "", text: e.mensagem_erro || "" }),
  )));
}

// ---------- histórico / modal ----------
async function abrirHistorico(produto) {
  const modal = $("modal");
  $("modal-titulo").textContent = produto.nome;
  $("modal-sub").textContent = "Carregando histórico…";
  $("modal-lojas").replaceChildren();
  $("grafico-aviso").hidden = true;
  if (!modal.open) modal.showModal();
  try {
    const h = await api("/api/produtos/historico", { id: produto.id });
    const dias = new Set(h.series.flatMap((s) => s.pontos.map((p) => p.dia)));
    $("modal-sub").textContent = `${h.series.length} loja(s) · ${dias.size} dia(s) de histórico`;
    desenharGrafico(h);
    const atuais = h.series.map((s) => ({ loja: s.loja, ultimo: s.pontos[s.pontos.length - 1], primeiro: s.pontos[0], nome: s.nome_produto }));
    const menor = Math.min(...atuais.map((a) => a.ultimo.preco));
    const oferta = (loja) => (produto.lojas || []).find((o) => o.loja === loja);
    $("modal-lojas").replaceChildren(...atuais.map((a) => {
      const variacao = a.primeiro.preco ? ((a.ultimo.preco / a.primeiro.preco) - 1) * 100 : 0;
      const o = oferta(a.loja);
      return el("div", { class: `loja-card ${a.ultimo.preco === menor && atuais.length > 1 ? "melhor" : ""}` },
        el("span", {}, dot(a.loja), a.loja),
        el("span", { class: "valor", text: brl.format(a.ultimo.preco) }),
        el("small", { text: a.primeiro.dia === a.ultimo.dia ? "1ª coleta registrada" : `${variacao >= 0 ? "+" : ""}${variacao.toFixed(1)}% desde ${new Date(a.primeiro.dia + "T00:00").toLocaleDateString("pt-BR")}` }),
        urlSegura(o?.url) ? el("a", { href: urlSegura(o.url), target: "_blank", rel: "noopener noreferrer", text: "Abrir na loja ↗" }) : "",
      );
    }));
  } catch (e) {
    $("modal-sub").textContent = `Erro: ${e.message}`;
  }
}

function desenharGrafico(h) {
  const aviso = $("grafico-aviso");
  if (estado.grafico) { estado.grafico.destroy(); estado.grafico = null; }
  if (!window.Chart) { aviso.textContent = "Não foi possível carregar o Chart.js (CDN). Verifique sua conexão."; aviso.hidden = false; return; }
  if (!h.series.length) { aviso.textContent = "Sem histórico registrado para este produto."; aviso.hidden = false; return; }
  const dias = [...new Set(h.series.flatMap((s) => s.pontos.map((p) => p.dia)))].sort();
  const datasets = h.series.map((s, i) => {
    const mapa = Object.fromEntries(s.pontos.map((p) => [p.dia, p.preco]));
    const cor = corLoja(s.loja, i);
    return { label: s.loja, data: dias.map((d) => mapa[d] ?? null), borderColor: cor, backgroundColor: cor + "33", pointBackgroundColor: cor, pointRadius: 5, pointHoverRadius: 7, borderWidth: 2.5, tension: .3, spanGaps: true, fill: h.series.length === 1 };
  });
  estado.grafico = new Chart($("grafico"), {
    type: "line",
    data: { labels: dias.map((d) => new Date(d + "T00:00").toLocaleDateString("pt-BR")), datasets },
    options: {
      responsive: true, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
      plugins: { legend: { labels: { color: "#e8ecff" } }, tooltip: { callbacks: { label: (c) => ` ${c.dataset.label}: ${brl.format(c.parsed.y)}` } } },
      scales: { x: { ticks: { color: "#a9b0d6" }, grid: { color: "#2a336044" } }, y: { ticks: { color: "#a9b0d6", callback: (v) => brl.format(v) }, grid: { color: "#2a336044" } } },
    },
  });
}

// ---------- eventos ----------
function iniciarEventos() {
  $("filtros").addEventListener("submit", (e) => e.preventDefault());
  $("busca").addEventListener("input", debounce((e) => { estado.busca = e.target.value.trim(); estado.pagina = 1; carregarProdutos(); }));
  $("filtro-loja").addEventListener("change", (e) => { estado.loja = e.target.value; estado.pagina = 1; carregarProdutos(); });
  $("filtro-categoria").addEventListener("change", (e) => { estado.categoria = e.target.value; estado.pagina = 1; carregarProdutos(); carregarRanking(); });
  document.querySelectorAll("#filtro-grupo .aba").forEach((b) => b.addEventListener("click", () => selecionarGrupo(b.dataset.grupo)));
  document.querySelectorAll("#filtro-ranking .aba").forEach((b) => b.addEventListener("click", () => selecionarRanking(b.dataset.ordem)));
  $("ordem").addEventListener("change", (e) => ordenar(e.target.value));
  $("anterior").addEventListener("click", () => { estado.pagina--; carregarProdutos(); });
  $("proxima").addEventListener("click", () => { estado.pagina++; carregarProdutos(); });
  $("atualizar").addEventListener("click", iniciar);
  $("fechar").addEventListener("click", () => $("modal").close());
  $("modal").addEventListener("click", (e) => { if (e.target === $("modal")) $("modal").close(); });
}

async function iniciar() {
  try {
    await carregarFiltros_unico();
    await Promise.all([carregarKpis(), carregarProdutos(), carregarRanking(), carregarExecucoes()]);
  } catch (e) {
    console.error(e);
    $("vazio").hidden = false;
    $("vazio").textContent = `Não foi possível falar com a API: ${e.message}`;
  }
}

let filtrosCarregados = false;
async function carregarFiltros_unico() {
  if (filtrosCarregados) { estado.lojas = await api("/api/lojas"); montarCabecalho(); return; }
  await carregarFiltros();
  filtrosCarregados = true;
}

iniciarEventos();
iniciar();
