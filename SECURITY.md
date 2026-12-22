# Segurança

## Como relatar uma falha

Use o relato privado do GitHub: [**Security → Report a vulnerability**](https://github.com/dantasraphael45-glitch/mesa-hub-ias/security/advisories/new).

Se essa opção não estiver disponível, abra uma [issue](https://github.com/dantasraphael45-glitch/mesa-hub-ias/issues) **sem nenhum detalhe sensível**, só pedindo um canal privado. Não publique passos de exploração, chaves ou dados de ninguém.

Se puder, informe no relato privado: a versão, o que acontece, como reproduzir e o impacto.

## O que a Mesa permite, por projeto

A Mesa existe para que IAs trabalhem no seu computador. Os itens abaixo são comportamento esperado, e você deve conhecê-los antes de usar.

- **Claude, pedidos de trabalho e retomada de conversas:** roda com `--dangerously-skip-permissions` e `--permission-mode bypassPermissions`. Não há pedido de confirmação. Ele tem o alcance do seu usuário do Windows: arquivos, comandos, plugins e conectores configurados. Pedidos novos recebem também `--add-dir` com o seu perfil. A pasta de trabalho (`MESA_PASTA`) é só o ponto de partida, **não** um limite.
- **Codex, pedidos de trabalho:** roda com `--sandbox workspace-write`. O limite de gravação (pasta de trabalho e, em imagens, a pasta de imagens geradas) é aplicado pelo próprio Codex, e a sua configuração do Codex também vale. A Mesa não restringe a leitura.
- **Pedidos só de texto:** Claude em modo `plan` sem ferramentas; Codex em sandbox somente leitura.
- **Aba PC:** executa o comando de PowerShell que você digitar, com as suas permissões.
- **Injeção de instruções:** arquivos, páginas, anexos e respostas de outras IAs podem conter texto que tente comandar o modelo. A Mesa marca esse material como dado em vários pontos, mas isso **não** é garantia.
- **Reserva por limite:** ligada por padrão; pode enviar o mesmo trabalho a outro serviço de IA. Veja a [referência](docs/referencia.md#reserva-por-limite-de-uso).

## Proteções da tela local

- escuta só em `127.0.0.1`;
- confere `Host` e `Origin`;
- token novo a cada inicialização para a API (menos `/api/ping`);
- cookie `HttpOnly` e `SameSite=Strict`, política de conteúdo restritiva;
- validação de anexos e recusa de programas e scripts.

**Limite conhecido:** o token protege contra sites abertos no navegador, não contra outros programas ou usuários do mesmo computador, que podem carregar a página local e receber o token. Não use a Mesa em computador compartilhado, não a exponha na rede e não a coloque atrás de um túnel ou proxy.

## Dados no disco

Histórico, anexos, backups e logs ficam na pasta do projeto (`data/` e `web/geradas/`) sem criptografia. Guarde chaves de preferência em `%LOCALAPPDATA%\Mesa\.env`.
