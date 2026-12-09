# PC Boost v4.0 — Otimizador Seguro para Windows (Trabalho & Jogos)

Aplicativo desktop ultraleve para Windows 10/11 com visual minimalista estilo **shadcn/ui (Zinc Dark)**, desenvolvido em Python puro (zero dependências externas em runtime) e distribuído como executável independente (`PC_Boost.exe`).

## Download (Windows 10/11)
Baixe a versão mais recente diretamente em **[Releases](https://github.com/juanhsantana/windows-pc-boost/releases/latest)**:
1. Faça o download de **`PC_Boost.exe`** (não precisa ter Python instalado).
2. Execute o arquivo e pressione **`Ctrl+K`** a qualquer momento para abrir a **Paleta de Comandos**.
3. Para recursos avançados (Hibernação, Ponto de Restauração, TRIM do SSD, HKLM/Tarefas, Telemetria e SFC/DISM), clique em **"Elevar para Admin"** no canto inferior esquerdo.

## Recursos & Arquitetura
* **Motor Win32 Nativo (`win32_native.py`):** leitura de plano de energia (`powrprof.dll`) e enumeração de processos (`Toolhelp32` + `psapi.dll`) sem subprocessos repetitivos (~0% CPU em segundo plano).
* **Bandeja do Sistema Nativa (`tray_icon.py`) & Boot Silencioso:** ícone Win32 `Shell_NotifyIconW` perto do relógio para manter **Auto-Boost** e **Auto-RAM** rodando em segundo plano, com opção de iniciar minimizado com o Windows (`--minimized`).
* **Armazenamento Seguro (`app_paths.py`):** backups, snapshots, configurações e logs rotativos em `%APPDATA%\PCBoost`, com **Instância Única (Win32 Mutex)** e *crash handler* global.
* **Painel & Telemetria:** gráficos *Sparkline* (últimos 60s) para CPU e RAM, diagnóstico de hardware e **Modo Simulação (*Dry-Run*)** mostrando o *Diff* (`Atual → Depois`) antes de aplicar perfis.
* **Modo Jogos & Memória RAM:**
  * **Auto-RAM (estilo ISLC):** enxuga memória ociosa automaticamente sempre que o uso passar do limite configurado (75–90%), com *cooldown* seguro;
  * **Enxugar RAM Ociosa (`K32EmptyWorkingSet`)** sob demanda sem fechar apps + relatório *Antes vs. Depois*;
  * **Fechar & Reabrir Apps de Trabalho** em 1 clique;
  * **Game Auto-Boost:** monitora jogos em segundo plano, ativa *Alto Desempenho* + prioridade de CPU (`HIGH_PRIORITY_CLASS`) ao abrir o jogo e restaura tudo ao sair.
* **Limpeza & Disco:**
  * **Limpeza Segura** do Windows com análise prévia;
  * **Cache por Aplicativo (estilo BleachBit):** Discord, Steam, Epic Games, Spotify, VS Code, Teams e Shaders GPU (sem apagar logins ou jogos);
  * **Mapa Visual de Pastas (estilo TreeSize):** ranqueamento rápido via `os.scandir` com barras proporcionais e navegação (*drill-down*);
  * **Controle de Hibernação (`hiberfil.sys`)** e **Caçador de Arquivos Grandes** (exclusão reversível para a Lixeira).
* **Otimizações, Privacidade & Debloater (estilo WinUtil / ShutUp10++):**
  * Desativação segura de busca Bing no Menu Iniciar, Widgets, ID de Publicidade, apps em segundo plano e Telemetria;
  * **Debloater UWP** com lista curada segura (nunca toca na Store, Defender ou Xbox Gaming Services) — tudo reinstalável pela Microsoft Store.
* **Inicialização, Snapshots & `winget`:** `HKCU`/`HKLM`/Pasta/Tarefas com busca, Snapshots versionados com *Diff*, Exportar/Importar perfil `.json`, TRIM, SFC, DISM e atualizador `winget`.

## Rodar pelo código-fonte & Build
```powershell
# Rodar testes automatizados (19 testes)
python -m unittest discover -s tests -v

# Executar interface em Python 3.12+
python app.py

# Compilar dist\PC_Boost.exe + checksum SHA-256
python build.py
```

## Licença
Distribuído sob a licença [MIT](LICENSE).
