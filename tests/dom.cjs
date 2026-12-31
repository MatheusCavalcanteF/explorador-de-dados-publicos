// Um DOM mínimo, só com o que web/consulta.js usa, para os testes da tela rodarem no Node sem navegador nem
// dependência. Não desenha nem calcula leiaute: toda caixa tem 800 x 40, e scrollIntoView só fica anotado.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { webcrypto } = require('node:crypto');

class Texto {
  constructor(texto) { this.texto = String(texto); this.pai = null; }

  get textContent() { return this.texto; }
}

class Elemento {
  constructor(documento, nome) {
    Object.assign(this, { documento, tagName: nome.toUpperCase(), nos: [], pai: null, atributos: new Map(), ouvintes: {}, dataset: {}, style: {}, digitado: null });
    this.hidden = false;
    this.offsetWidth = 100;
    this.offsetHeight = 20;
  }

  // Árvore
  get children() { return this.nos.filter((n) => n instanceof Elemento); }

  get isConnected() { return this === this.documento.body || Boolean(this.pai && this.pai.isConnected); }

  cloneNode(profundo) {
    const copia = this.documento.createElement(this.tagName);
    for (const [nome, valor] of this.atributos) copia.setAttribute(nome, valor);
    if (profundo) copia.append(...this.nos.map((n) => n instanceof Texto ? n.textContent : n.cloneNode(true)));
    return copia;
  }

  get textContent() { return this.nos.map((n) => n.textContent).join(''); }

  set textContent(texto) { this.replaceChildren(...(texto === '' ? [] : [texto])); }

  por(novos, k) {
    for (const n of novos) if (n instanceof Elemento) n.remove();
    const lugar = Math.min(k, this.nos.length);
    const nos = novos.map((n) => (n instanceof Elemento ? n : new Texto(n)));
    for (const n of nos) n.pai = this;
    this.nos.splice(lugar, 0, ...nos);
  }

  append(...novos) { this.por(novos, this.nos.length); }

  appendChild(novo) { this.por([novo], this.nos.length); return novo; }

  prepend(...novos) { this.por(novos, 0); }

  after(...novos) { this.pai.por(novos, this.pai.nos.indexOf(this) + 1); }

  insertBefore(novo, antes) {
    novo.remove();
    this.por([novo], antes ? this.nos.indexOf(antes) : this.nos.length);
    return novo;
  }

  replaceChildren(...novos) {
    for (const n of [...this.nos]) if (n instanceof Elemento) n.remove();
    this.nos = [];
    this.por(novos, 0);
  }

  // Como no navegador, tirar da página o elemento com o foco leva o foco ao body.
  remove() {
    const { documento } = this;
    if (this.isConnected) {
      for (let e = documento.activeElement; e; e = e.pai) if (e === this) { documento.activeElement = documento.body; break; }
      documento.retirados.push(this);
    }
    if (this.pai) this.pai.nos = this.pai.nos.filter((n) => n !== this);
    this.pai = null;
  }

  descendentes() { return this.children.flatMap((e) => [e, ...e.descendentes()]); }

  combina(simples) {
    return (simples.match(/[#.]?[\w-]+/g) || []).every((p) => (p[0] === '#' ? this.id === p.slice(1)
      : p[0] === '.' ? (this.getAttribute('class') || '').split(' ').includes(p.slice(1)) : this.tagName === p.toUpperCase()));
  }

  // Seletores de elemento, #id e .classe, com descendente: é o que a tela e os testes usam.
  querySelectorAll(seletor) {
    const partes = seletor.trim().split(/\s+/);
    return this.descendentes().filter((e) => {
      if (!e.combina(partes[partes.length - 1])) return false;
      let k = partes.length - 2;
      for (let p = e.pai; p && k >= 0; p = p.pai) if (p.combina(partes[k])) k -= 1;
      return k < 0;
    });
  }

  querySelector(seletor) { return this.querySelectorAll(seletor)[0] || null; }

  // Atributos
  setAttribute(nome, valor) {
    this.atributos.set(nome, String(valor));
    if (nome.startsWith('data-')) this.dataset[nome.slice(5)] = String(valor);
  }

  getAttribute(nome) { return this.atributos.has(nome) ? this.atributos.get(nome) : null; }

  get id() { return this.getAttribute('id') || ''; }

  get disabled() { return this.atributos.has('disabled'); }

  get value() {
    if (this.digitado !== null) return this.digitado;
    if (this.tagName !== 'SELECT') return this.getAttribute('value') || '';
    const escolhida = this.children.find((o) => o.atributos.has('selected')) || this.children[0];
    return escolhida ? escolhida.getAttribute('value') : '';
  }

  set value(valor) { this.digitado = valor; }

  get viewBox() {
    const [x, y, width, height] = this.getAttribute('viewBox').split(' ').map(Number);
    return { baseVal: { x, y, width, height } };
  }

  // Eventos e foco
  addEventListener(tipo, ouvinte) { (this.ouvintes[tipo] ||= []).push(ouvinte); }

  disparar(tipo, dados = {}) {
    const evento = { target: this, type: tipo, preventDefault() {}, ...dados };
    if (this.isConnected) for (const f of this.documento.captura[tipo] || []) f(evento);
    for (let e = this; e; e = e.pai) for (const f of e.ouvintes[tipo] || []) f(evento);
  }

  click() { if (!this.disabled) { this.focus(); this.disparar('click'); } }

  focus() { if (this.isConnected && !this.disabled) this.documento.activeElement = this; }

  scrollIntoView() { this.documento.rolagens.push(this.id); }

  getBoundingClientRect() { return { left: 0, top: 0, x: 0, y: 0, width: 800, height: 40, bottom: 40, right: 800 }; }
}

// Abre a página: os elementos fixos do HTML, o endereço com o histórico, e os arquivos do site por `buscar`, que
// devolve os bytes, null ou uma promessa deles, e recebe também o modo de cache do pedido. `scripts` são os textos na ordem da página.
// `cripto` é o crypto do navegador: num endereço http que não é localhost, ele vem sem `subtle`.
const abrir = ({ fixos, scripts, buscar, estado, parametros = '', cripto = { subtle: webcrypto.subtle } }) => {
  const documento = { activeElement: null, retirados: [], rolagens: [], title: 'Consulta · Site', documentElement: null };
  documento.createElement = (nome) => new Elemento(documento, nome);
  documento.createElementNS = (_, nome) => new Elemento(documento, nome);
  documento.body = documento.createElement('body');
  documento.activeElement = documento.body;
  documento.getElementById = (id) => documento.body.descendentes().find((e) => e.id === id) || null;
  documento.querySelector = (s) => documento.body.querySelector(s);
  documento.querySelectorAll = (s) => documento.body.querySelectorAll(s);
  documento.addEventListener = () => {};
  for (const [nome, id, texto] of fixos) {
    const e = documento.createElement(nome);
    e.setAttribute('id', id);
    if (texto) e.textContent = texto;
    documento.body.append(e);
  }

  const janela = { ouvintes: {}, scrollY: 0, innerWidth: 1280, innerHeight: 900 };
  documento.captura = {};
  janela.addEventListener = (tipo, f, captura) => {
    const lista = captura ? documento.captura : janela.ouvintes;
    (lista[tipo] ||= []).push(f);
  };
  janela.scrollTo = (_, y) => { janela.scrollY = y; documento.rolagens.push(y); };
  const lugar = { get href() { return `https://exemplo.org/site/consulta/${parametros}${entradas[aqui]}`; }, get hash() { return entradas[aqui]; }, reload() {} };
  const entradas = [estado ? `#${estado}` : ''];
  let aqui = 0;
  // O endereço muda por fora da tela: pelo histórico ou por um link. O hashchange só sai se o texto for outro.
  const ir = (n) => {
    if (n < 0 || n >= entradas.length) return;
    const antes = entradas[aqui];
    aqui = n;
    if (entradas[aqui] !== antes) for (const f of janela.ouvintes.hashchange || []) f({});
  };
  const historico = {
    get length() { return entradas.length; },
    pushState(_, __, url) { entradas.splice(aqui + 1, Infinity, url); aqui += 1; },
    replaceState(_, __, url) { entradas[aqui] = url; },
    back() { ir(aqui - 1); },
    forward() { ir(aqui + 1); },
  };
  const seguir = (url) => { entradas.splice(aqui + 1, Infinity, url); ir(aqui + 1); };

  const pedidos = [];
  const fetch = async (url, opcoes = {}) => {
    const caminho = new URL(url, 'https://exemplo.org/site/consulta/').pathname.replace('/site/', '');
    pedidos.push(caminho);
    const bytes = await buscar(caminho, opcoes.cache || 'default');
    return { ok: Boolean(bytes), status: bytes ? 200 : 404, json: async () => JSON.parse(bytes.toString('utf-8')),
      arrayBuffer: async () => bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) };
  };
  const contexto = vm.createContext({ document: documento, window: janela, location: lugar, history: historico, navigator: {}, crypto: cripto, fetch, setTimeout, clearTimeout,
    getComputedStyle: (e) => ({ getPropertyValue: (nome) => e?.getAttribute(nome) || '' }),
    Image: class {}, XMLSerializer: class { serializeToString(svg) { documento.svgDoPng = svg; return ''; } },
    URL, Blob, console, ArrayBuffer, DataView, Uint8Array, TextDecoder, TextEncoder, encodeURIComponent, decodeURIComponent });
  for (const texto of scripts) vm.runInContext(texto, contexto);
  return { documento, janela, historico, lugar, seguir, pedidos, contexto };
};

// A tela de um site construído, com os scripts e os arquivos dele, e o que os testes fazem nela.
const telaDe = (site, parametros, ajustarCatalogo, ajustarScript = (_, texto) => texto) => {
  const pagina = fs.readFileSync(path.join(site, 'consulta/index.html'), 'utf-8');
  const doHtml = (padrao) => padrao.exec(pagina)[1];
  const FIXOS = [['h1', 'titulo', doHtml(/<h1[^>]*id="titulo">(.*?)<\/h1>/)], ['p', 'lead', doHtml(/<p[^>]*id="lead">(.*?)<\/p>/)], ['div', 'pergunta'], ['div', 'entendido'],
    ['main', 'paineis'], ['p', 'anuncio'], ['script', 'catalogo', doHtml(/<script type="application\/json" id="catalogo">(.*?)<\/script>/s)]];
  if (ajustarCatalogo) {
    const campo = FIXOS.find(([, id]) => id === 'catalogo');
    const catalogo = JSON.parse(campo[2]);
    ajustarCatalogo(catalogo);
    campo[2] = JSON.stringify(catalogo);
  }
  const SCRIPTS = [...pagina.matchAll(/<script src="\.\.\/([\w.]+)(?:\?v=[a-f0-9]{16})?" defer>/g)]
    .map((m) => ajustarScript(m[1], fs.readFileSync(path.join(site, m[1]), 'utf-8')));

  const ate = async (condicao, oque) => {
    for (let k = 0; k < 400; k += 1) {
      if (condicao()) return;
      await new Promise((r) => setTimeout(r, 5));
    }
    throw new Error(`não aconteceu: ${oque}`);
  };

  // `buscar` troca o caminho pedido por outro, por null (não existe) ou pelos bytes que o navegador recebe, na hora ou por promessa.
  return async (estado, buscar = (p) => p, cripto = undefined) => {
    const t = abrir({ fixos: FIXOS, scripts: SCRIPTS, estado, cripto, parametros, buscar: async (caminho, cache) => {
      const achado = await buscar(caminho, cache);
      if (Buffer.isBuffer(achado)) return achado;
      const alvo = path.join(site, achado || 'nao-existe');
      return fs.existsSync(alvo) ? fs.readFileSync(alvo) : null;
    } });
    const id = (nome) => t.documento.getElementById(nome);
    const tela = {
      ...t,
      id,
      tem: (nome) => Boolean(id(nome)),
      estado: () => t.lugar.hash.slice(1),
      foco: () => t.documento.activeElement.id,
      paineis: () => t.documento.querySelectorAll('.resultado').map((e) => e.querySelector('h2').textContent),
      avisos: () => t.documento.querySelectorAll('.nota--aviso'),
      // A tela se refaz depois de promessas já resolvidas: basta deixar a fila andar.
      assentar: async () => { await new Promise((r) => setTimeout(r, 5)); await ate(() => !t.documento.querySelector('.carregando'), 'fim da leitura da série'); },
      clicar: async (nome) => { assert.ok(id(nome), `não há #${nome}`); id(nome).click(); await tela.assentar(); },
      escolher: async (campo, texto) => {
        id(campo).focus();
        id(campo).value = texto;
        id(campo).disparar('input');
        id(campo).disparar('keydown', { key: 'Enter' });
        await tela.assentar();
      },
      perguntar: async (texto) => { id('pergunta-texto').focus(); id('pergunta-texto').value = texto; id('pergunta-enviar').disparar('submit'); await tela.assentar(); },
      resposta: () => id('pergunta-resposta'),
      mudar: async (campo, valor) => { id(campo).focus(); id(campo).value = valor; id(campo).disparar('change'); await tela.assentar(); },
      voltar: async () => { t.historico.back(); await tela.assentar(); },
      avancar: async () => { t.historico.forward(); await tela.assentar(); },
      dito: async (texto) => ate(() => id('anuncio').textContent === texto, `anúncio "${texto}", e não "${id('anuncio').textContent}"`),
    };
    await ate(() => t.documento.querySelector('.resultado') || t.documento.querySelector('.inicio') || t.documento.querySelector('.recusa'), 'primeira tela');
    await tela.assentar();
    return tela;
  };
};

module.exports = { abrir, telaDe };
