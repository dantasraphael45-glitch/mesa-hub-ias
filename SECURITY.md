# Segurança

## Como relatar uma falha

Use o relato privado do GitHub: [**Security → Report a vulnerability**](https://github.com/dantasraphael45-glitch/mesa-hub-ias/security/advisories/new).

Se essa opção não estiver disponível, abra uma [issue](https://github.com/dantasraphael45-glitch/mesa-hub-ias/issues) **sem nenhum detalhe sensível**, só pedindo um canal privado. Não publique passos de exploração, chaves ou dados de ninguém.

Se puder, informe no relato privado: a versão, o que acontece, como reproduzir e o impacto.

## O que a Mesa permite, por projeto

A Mesa existe para que IAs trabalhem no seu computador. Os itens abaixo são comportamento esperado, e você deve conhecê-los antes de usar.

- **Claude em modo seguro** é o padrão de instalações novas. A Mesa solicita à CLI acesso de leitura e edição na pasta de trabalho, com leitura adicional das pastas de anexos citadas. A lista de ferramentas exclui comandos, acesso à web, plugins e conectores. A proteção depende da CLI e não equivale a isolamento pelo Windows.
- **Claude em modo livre** pode agir com os direitos do usuário do Windows, inclusive executar comandos sem confirmação e usar plugins e conectores. A pasta de trabalho é o ponto de partida. Instalações antigas com histórico podem manter esse modo após a atualização. Confira **Mais → Permissão e reserva**.
- **Projetos e fila.** A memória do projeto acompanha os pedidos. Não inclua credenciais. A fila pode iniciar tarefas enquanto a janela estiver fechada. Para evitar novas execuções, pause a fila antes de sair.
- **Codex, pedidos de trabalho:** roda com `--sandbox workspace-write`. O limite de gravação (pasta de trabalho e, em imagens, a pasta de imagens geradas) é aplicado pelo próprio Codex, e a sua configuração do Codex também vale. A Mesa não restringe a leitura.
- **Pedidos só de texto:** Claude em modo `plan` sem ferramentas; Codex em sandbox somente leitura.
- **Aba PC:** executa o comando de PowerShell que você digitar, com as suas permissões.
- **Injeção de instruções:** arquivos, páginas, anexos e respostas de outras IAs podem conter texto que tente comandar o modelo. A Mesa marca esse material como dado em vários pontos, mas isso **não** é garantia.
- **Reserva por limite** vem desligada em instalações novas. Quando ligada, pode encaminhar o pedido e trabalho parcial a outro serviço. Confira a configuração após atualizar uma instalação antiga.

## Proteções da tela local

- escuta só em `127.0.0.1`;
- confere `Host` e `Origin`;
- `abrir.py` gera um bilhete de uso único com validade de três minutos. A pasta `%LOCALAPPDATA%\Mesa\entrada` guarda o hash para a conferência. O navegador troca o bilhete em `POST /api/entrar` pelo cookie de acesso.
- O token da API muda quando o servidor reinicia. Apenas `/api/ping` e `/api/entrar` dispensam o token.
- cookie `HttpOnly` e `SameSite=Strict`, política de conteúdo restritiva;
- validação de anexos e recusa de programas e scripts.

**Limites conhecidos.** A proteção depende das permissões da pasta de entrada. Administradores e programas na mesma conta podem obter acesso. O bilhete passa pela linha de comando do navegador. Cookies de `127.0.0.1` podem chegar a outros serviços locais em portas diferentes. Evite servidores locais desconhecidos e mantenha a Mesa fora de redes, túneis e proxies.

## Dados no disco

Histórico, memória dos projetos, fila, anexos, backups e logs ficam em disco sem criptografia da Mesa. Restrinja o acesso às pastas do aplicativo e de trabalho. Guarde chaves de preferência em `%LOCALAPPDATA%\Mesa\.env`.
