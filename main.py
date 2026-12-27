import asyncio
import base64
import hashlib
import html
import json
import re
import subprocess
from pathlib import Path

import edge_tts
import streamlit as st
import streamlit.components.v1 as components

BASE_DIR = Path(__file__).parent
AUDIO_DIR = BASE_DIR / "audios"
FILA_FILE = BASE_DIR / "ofertas_tinoco.json"
BLOCO_FINAL = BASE_DIR / "bloco_ofertas.mp3"
ABERTURA_FILE = BASE_DIR / "abertura.mp3"
ENCERRAMENTO_FILE = BASE_DIR / "encerramento.mp3"
TRILHA_FILE = BASE_DIR / "trilha.mp3"

VOZES_PT_BR = {
    "Antonio (masculino, firme)": "pt-BR-AntonioNeural",
    "Donato (masculino, locução)": "pt-BR-DonatoNeural",
    "Fabio (masculino, grave)": "pt-BR-FabioNeural",
    "Francisca (feminina, natural)": "pt-BR-FranciscaNeural",
    "Thalita (feminina, leve)": "pt-BR-ThalitaNeural",
}

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@600;800&display=swap');
.block-container {max-width: 760px; padding-top: 3.5rem;}
h1, h2, h3, .topo, .etiqueta {font-family: 'Barlow Condensed', sans-serif !important;}
.topo {background: #B5121B; color: #fff; padding: 18px 20px; border-radius: 14px;
       border-bottom: 6px solid #FFD100; margin-bottom: 8px;}
.topo b {display: block; font-size: 2.1rem; font-weight: 800; line-height: 1.05;}
.topo span {font-size: 1.15rem; opacity: .9;}
.etiqueta {background: #FFD100; color: #1A1A1A; border-radius: 10px; padding: 10px 16px;
           display: flex; justify-content: space-between; align-items: center; gap: 12px;
           margin: 4px 0 8px;}
.etiqueta span {font-size: 1.3rem; font-weight: 600; line-height: 1.1;}
.etiqueta b {font-size: 2rem; font-weight: 800; color: #B5121B; white-space: nowrap;}
.stButton button, .stDownloadButton button {width: 100%; min-height: 46px;
       border-radius: 10px; font-weight: 600;}
</style>
"""

AUDIO_DIR.mkdir(parents=True, exist_ok=True)
st.set_page_config(page_title="Locutor de Ofertas", page_icon="📢", layout="centered")
st.markdown(CSS, unsafe_allow_html=True)


def audio_valido(caminho: Path) -> bool:
    return caminho.is_file() and caminho.stat().st_size > 0


def carregar_fila() -> list[dict]:
    if not FILA_FILE.exists():
        return []
    try:
        return json.loads(FILA_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []


def salvar_fila(itens: list[dict]) -> None:
    FILA_FILE.write_text(json.dumps(itens, ensure_ascii=False, indent=2), encoding="utf-8")


def ler_preco(valor: str) -> tuple[int, int] | None:
    limpo = re.sub(r"[^\d,\.]", "", valor)
    if not re.search(r"\d", limpo):
        return None
    if "," in limpo:
        inteiro, dec = limpo.split(",", 1)
    elif "." in limpo and len(limpo.rsplit(".", 1)[1]) == 2:
        inteiro, dec = limpo.rsplit(".", 1)
    else:
        inteiro, dec = limpo, ""
    inteiro = re.sub(r"\D", "", inteiro)
    dec = (re.sub(r"\D", "", dec) + "00")[:2]
    return int(inteiro or "0"), int(dec)


def formatar_preco(preco: tuple[int, int]) -> str:
    return f"{preco[0]:,}".replace(",", ".") + f",{preco[1]:02d}"


def preco_para_fala(preco: tuple[int, int]) -> str:
    reais, centavos = preco
    partes = []
    if reais or not centavos:
        partes.append(f"{reais} {'real' if reais == 1 else 'reais'}")
    if centavos:
        partes.append(f"{centavos} {'centavo' if centavos == 1 else 'centavos'}")
    return " e ".join(partes)


def montar_roteiro(saudacao, produto, preco, unidade, mercado, regiao, so_oferta):
    nome = f"{produto.strip()} {unidade.strip()}".strip()
    tela = f"{nome} por R$ {formatar_preco(preco)}"
    fala = f"{nome} por {preco_para_fala(preco)}"
    if so_oferta:
        return tela + ".", fala + "."
    inicio = f"{saudacao.strip()} "
    fim = f", só aqui no {mercado.strip()} em {regiao.strip()}."
    return inicio + tela + fim, inicio + fala + fim


def gerar_mp3_edge(texto: str, voz_id: str, velocidade: int, tom: int) -> Path:
    chave = hashlib.md5(f"{texto}|{voz_id}|{velocidade}|{tom}".encode()).hexdigest()[:12]
    destino = AUDIO_DIR / f"edge_{chave}.mp3"
    if not audio_valido(destino):
        temp = destino.with_suffix(".tmp")
        voz = edge_tts.Communicate(
            text=texto, voice=voz_id, rate=f"{velocidade:+d}%", pitch=f"{tom:+d}Hz"
        )
        asyncio.run(voz.save(str(temp)))
        temp.replace(destino)
    return destino


def data_uri(caminho: Path) -> str:
    return "data:audio/mpeg;base64," + base64.b64encode(caminho.read_bytes()).decode("ascii")


def render_playlist_loop(itens, pausa_seg, incluir_abertura, incluir_encerramento):
    faixas = []
    if incluir_abertura and audio_valido(ABERTURA_FILE):
        faixas.append({"titulo": "Abertura", "src": data_uri(ABERTURA_FILE)})
    for i, item in enumerate(itens):
        arq = Path(item.get("arquivo", ""))
        if audio_valido(arq):
            faixas.append({"titulo": f"{i + 1}. {item['produto']} — R$ {item['preco']}",
                           "src": data_uri(arq)})
    if incluir_encerramento and audio_valido(ENCERRAMENTO_FILE):
        faixas.append({"titulo": "Encerramento", "src": data_uri(ENCERRAMENTO_FILE)})
    if not faixas:
        st.info("Cadastre uma oferta na aba Ofertas para começar a tocar.")
        return

    pagina = """
<style>
body {margin:0; font-family:system-ui,sans-serif;}
.caixa {background:#1F2430; color:#fff; border-radius:14px; padding:16px;}
#atual {font-size:20px; font-weight:700; color:#FFD100;}
#ciclo {font-size:13px; opacity:.7; margin:2px 0 12px;}
.botoes {display:flex; gap:8px;}
button {flex:1; min-height:46px; border:0; border-radius:10px; font-weight:700; cursor:pointer;
        background:#3A4152; color:#fff;}
#play {flex:2; background:#178A4C;}
audio {width:100%; margin-top:10px;}
ul {list-style:none; padding:0; margin:10px 0 0; font-size:14px; max-height:150px; overflow:auto;}
li {padding:6px 8px; border-radius:6px; opacity:.75;}
li.ativa {background:#3A4152; opacity:1; font-weight:700;}
</style>
<div class="caixa">
  <div id="atual"></div><div id="ciclo"></div>
  <div class="botoes">
    <button id="play">Tocar em loop</button>
    <button id="next">Próxima</button>
    <button id="stop">Parar</button>
  </div>
  <audio id="player" controls></audio>
  <ul id="lista"></ul>
</div>
<script>
const faixas = __FAIXAS__, pausa = __PAUSA__;
const $ = id => document.getElementById(id);
const player = $("player");
let idx = 0, ciclo = 1, rodando = false, timer = null;
function tocar(i, auto) {
  clearTimeout(timer);
  if (i >= faixas.length) ciclo++;
  idx = i % faixas.length;
  player.src = faixas[idx].src;
  $("atual").textContent = faixas[idx].titulo;
  $("ciclo").textContent = "Volta " + ciclo;
  $("lista").replaceChildren(...faixas.map((f, n) => {
    const li = document.createElement("li");
    li.textContent = f.titulo;
    if (n === idx) li.className = "ativa";
    return li;
  }));
  if (auto) player.play().catch(() => {});
}
player.onended = () => { if (rodando) timer = setTimeout(() => tocar(idx + 1, true), pausa); };
$("play").onclick = () => { rodando = true; tocar(idx, true); };
$("next").onclick = () => tocar(idx + 1, rodando);
$("stop").onclick = () => { rodando = false; clearTimeout(timer); player.pause(); };
tocar(0, false);
</script>
"""
    dados = json.dumps(faixas, ensure_ascii=False).replace("</", "<\\/")
    pagina = pagina.replace("__PAUSA__", str(int(pausa_seg * 1000))).replace("__FAIXAS__", dados)
    components.html(pagina, height=420)


def montar_bloco_ffmpeg(itens, usar_abertura, usar_encerramento, usar_trilha,
                        volume_trilha, tratar_voz) -> tuple[bool, str]:
    sequencia = [Path(i.get("arquivo", "")) for i in itens]
    sequencia = [p for p in sequencia if audio_valido(p)]
    if usar_abertura and audio_valido(ABERTURA_FILE):
        sequencia.insert(0, ABERTURA_FILE)
    if usar_encerramento and audio_valido(ENCERRAMENTO_FILE):
        sequencia.append(ENCERRAMENTO_FILE)
    if not sequencia:
        return False, "Nenhum áudio válido na fila."

    cmd = ["ffmpeg", "-y"]
    filtros = []
    for n, arq in enumerate(sequencia):
        cmd += ["-i", str(arq)]
        # padroniza os áudios antes de juntar (vinhetas e voz têm formatos diferentes)
        filtros.append(f"[{n}:a]aresample=44100,aformat=channel_layouts=stereo[a{n}]")
    entradas = "".join(f"[a{n}]" for n in range(len(sequencia)))
    tratamento = (
        "highpass=f=90,lowpass=f=7800,equalizer=f=180:t=q:w=1.2:g=3,"
        "acompressor=threshold=-18dB:ratio=3:attack=10:release=120,volume=1.15"
        if tratar_voz else "anull"
    )
    filtros.append(f"{entradas}concat=n={len(sequencia)}:v=0:a=1,{tratamento}[voz]")
    saida = "[voz]"
    if usar_trilha and audio_valido(TRILHA_FILE):
        cmd += ["-stream_loop", "-1", "-i", str(TRILHA_FILE)]
        filtros.append(f"[{len(sequencia)}:a]volume={volume_trilha:.2f}[bg]")
        filtros.append("[voz][bg]amix=inputs=2:duration=first:dropout_transition=2[out]")
        saida = "[out]"
    cmd += ["-filter_complex", ";".join(filtros), "-map", saida,
            "-c:a", "libmp3lame", "-b:a", "128k", str(BLOCO_FINAL)]

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True)
    except FileNotFoundError:
        return False, "ffmpeg não encontrado. Instale o ffmpeg e tente de novo."
    if proc.returncode != 0:
        return False, proc.stderr[-400:]
    return True, f"Bloco pronto com {len(sequencia)} faixas."


def etiqueta(nome: str, preco: str) -> None:
    st.markdown(
        f'<div class="etiqueta"><span>{html.escape(nome)}</span>'
        f"<b>R$ {html.escape(preco)}</b></div>",
        unsafe_allow_html=True,
    )


fila = carregar_fila()
topo = st.empty()
aba_ofertas, aba_tocar, aba_ajustes = st.tabs(["Ofertas", "Tocar", "Ajustes"])

with aba_ajustes:
    st.subheader("Dados da loja")
    mercado = st.text_input("Mercado", value="Mercado Tinoco")
    regiao = st.text_input("Bairro / Referência", value="São Vicente de Paula")
    saudacao = st.text_input("Saudação", value="Olá, família vicentina.")

    st.subheader("Voz")
    voz_label = st.selectbox("Voz neural", list(VOZES_PT_BR))
    velocidade_pct = st.slider("Velocidade (%)", -15, 30, 12)
    tom_hz = st.slider("Tom (Hz)", -12, 12, -2)

    st.subheader("Vinhetas e trilha")
    usar_abertura = st.checkbox("Usar abertura.mp3", value=ABERTURA_FILE.exists())
    usar_encerramento = st.checkbox("Usar encerramento.mp3", value=ENCERRAMENTO_FILE.exists())
    usar_trilha = st.checkbox("Usar trilha.mp3 (no bloco final)", value=TRILHA_FILE.exists())
    volume_trilha = st.slider("Volume da trilha", 0.05, 0.35, 0.14, 0.01)
    tratar_voz = st.checkbox("Realçar voz (equalizador e compressor)", value=True)
    so_oferta = st.checkbox(
        "Falar só produto e preço (vinhetas já dizem o resto)",
        value=ABERTURA_FILE.exists() and ENCERRAMENTO_FILE.exists(),
    )

topo.markdown(
    f'<div class="topo"><b>Locutor de Ofertas</b><span>{html.escape(mercado)}</span></div>',
    unsafe_allow_html=True,
)

with aba_ofertas:
    with st.container(border=True):
        produto = st.text_input("Produto", value="Nescafé")
        col1, col2 = st.columns(2)
        preco_txt = col1.text_input("Preço (ex.: 35,90)", value="35,90")
        unidade = col2.text_input("Unidade (opcional)")
        preco = ler_preco(preco_txt)
        pronto = bool(produto.strip()) and preco is not None

        if pronto:
            tela, fala = montar_roteiro(
                saudacao, produto, preco, unidade, mercado, regiao, so_oferta
            )
            etiqueta(f"{produto.strip()} {unidade.strip()}", formatar_preco(preco))
            st.caption(f"O locutor vai dizer: {tela}")
        else:
            st.warning("Preencha o produto e o preço.")

        if st.button("Gerar locução e adicionar", type="primary", disabled=not pronto):
            try:
                with st.spinner("Gravando a locução..."):
                    mp3 = gerar_mp3_edge(fala, VOZES_PT_BR[voz_label], velocidade_pct, tom_hz)
            except Exception as erro:
                st.error(f"Não foi possível gerar a voz. Confira a internet ou troque a voz. ({erro})")
            else:
                fila.append({
                    "produto": produto.strip(), "preco": formatar_preco(preco),
                    "unidade": unidade.strip(), "voz": voz_label,
                    "roteiro": tela, "arquivo": str(mp3),
                })
                salvar_fila(fila)
                st.toast(f"{produto.strip()} adicionado à fila")

    st.subheader(f"Fila de ofertas ({len(fila)})")
    if not fila:
        st.info("Nenhuma oferta cadastrada ainda.")
    for i, item in enumerate(fila):
        with st.container(border=True):
            etiqueta(f"{item['produto']} {item.get('unidade', '')}", item["preco"])
            st.caption(f"{item.get('voz', '')}: {item['roteiro']}")
            arq = Path(item.get("arquivo", ""))
            if audio_valido(arq):
                st.audio(str(arq), format="audio/mp3")
            if st.button("Remover", key=f"rem_{i}"):
                fila.pop(i)
                salvar_fila(fila)
                st.rerun()
    if fila and st.button("Limpar fila"):
        salvar_fila([])
        st.rerun()

with aba_tocar:
    pausa_seg = st.slider("Pausa entre faixas (segundos)", 0.0, 5.0, 1.2, 0.2)
    render_playlist_loop(fila, pausa_seg, usar_abertura, usar_encerramento)

    if fila:
        st.subheader("Arquivo para caixa de som ou rádio")
        if st.button("Montar bloco final", type="primary"):
            with st.spinner("Montando o bloco..."):
                ok, msg = montar_bloco_ffmpeg(
                    fila, usar_abertura, usar_encerramento,
                    usar_trilha, volume_trilha, tratar_voz,
                )
            (st.success if ok else st.error)(msg)
        if BLOCO_FINAL.exists():
            st.audio(str(BLOCO_FINAL), format="audio/mp3")
            st.download_button(
                "Baixar MP3", data=BLOCO_FINAL.read_bytes(),
                file_name="bloco_ofertas.mp3", mime="audio/mpeg",
            )
