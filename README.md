# PC Boost v3.0 — Otimizador Seguro para Windows (Trabalho & Jogos)

Aplicativo desktop ultraleve para Windows 10/11 com visual minimalista estilo **shadcn/ui (Zinc Dark)**, desenvolvido em Python puro (zero dependências externas em runtime) e distribuído como executável independente (`PC_Boost.exe`).

## Download (Windows 10/11)
Baixe a versão mais recente diretamente em **[Releases](https://github.com/juanhsantana/windows-pc-boost/releases/latest)**:
1. Faça o download de **`PC_Boost.exe`** (não precisa ter Python instalado).
2. Execute o arquivo e pressione **`Ctrl+K`** a qualquer momento para abrir a **Paleta de Comandos**.
3. Para recursos avançados (Hibernação, Ponto de Restauração, TRIM do SSD, HKLM/Tarefas e SFC/DISM), clique em **"Elevar para Admin"** no canto inferior esquerdo.

## Recursos & Arquitetura
* **Motor Win32 Nativo (`win32_native.py`):** leitura de plano de energia (`powrprof.dll`) e enumeração de processos (`Toolhelp32` + `psapi.dll`) sem subprocessos repetitivos (~0% CPU em segundo plano).
* **Armazenamento Seguro (`app_paths.py`):** backups, snapshots, configurações e logs rotativos em `%APPDATA%\PCBoost`, com **Instância Única (Win32 Mutex)** e *crash handler* global.
* **Painel & Telemetria:** gráficos *Sparkline* (últimos 60s) para CPU e RAM, diagnóstico de hardware e **Modo Simulação (*Dry-Run*)** mostrando o *Diff* (`Atual → Depois`) antes de aplicar perfis.
* **Modo Jogos & Memória RAM:**
  * **Enxugar RAM Ociosa (`K32EmptyWorkingSet`)** sem fechar apps, com relatório *Antes vs. Depois*;
  * **Fechar & Reabrir Apps de Trabalho** em 1 clique;
  * **Game Auto-Boost:** monitora jogos cadastrados em segundo plano, ativa *Alto Desempenho* + prioridade de CPU (`HIGH_PRIORITY_CLASS`) ao abrir o jogo e restaura tudo automaticamente ao sair.
* **Limpeza & Disco:** limpeza segura com análise prévia, controle de Hibernação (`hiberfil.sys`) e caçador de arquivos grandes/instaladores com busca instantânea e exclusão reversível para a Lixeira.
* **Inicialização & Processos:** gerencia `HKCU`, `HKLM`, `Pasta Inicializar` e `Tarefas Agendadas` de terceiros com busca/filtro + lista de processos agrupada ou por PID.
* **Manutenção, Snapshots & `winget`:** Snapshots versionados com *Diff* e restauração seletiva, Exportar/Importar perfil `.json`, Ponto de Restauração, TRIM do SSD, SFC, DISM e atualizador `winget`.

## Rodar pelo código-fonte & Build
```powershell
# Rodar testes automatizados
python -m unittest discover -s tests -v

# Executar interface em Python 3.12+
python app.py

# Compilar dist\PC_Boost.exe + checksum SHA-256
python build.py
```

## Licença
Distribuído sob a licença [MIT](LICENSE).
