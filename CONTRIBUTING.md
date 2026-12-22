# Como contribuir

Obrigado pelo interesse. Relatos de erro, sugestões e correções são bem-vindos, em português ou em inglês.

## Relatar um erro ou sugerir algo

Abra uma [issue](https://github.com/dantasraphael45-glitch/mesa-hub-ias/issues/new/choose) usando um dos modelos.

- **Não cole** chaves, tokens, conteúdo de conversas particulares nem caminhos que mostrem o seu nome. Revise o trecho de `data/servidor.log` antes de enviar.
- Falhas de segurança **não** vão em issue com detalhes: veja [SECURITY.md](SECURITY.md).

## Enviar uma mudança

1. Faça um fork e crie um ramo para a mudança.
2. Rode a Mesa com `py -3 abrir.py` e confira o que você mudou.
3. Rode os testes:

   ```powershell
   py -3 -I -m unittest discover -s tests -v
   ```

4. Abra o pull request explicando o que mudou e como testar.

## Regras do projeto

- **Só a biblioteca padrão do Python.** Não adicione dependências, nem na tela (HTML, CSS e JavaScript sem bibliotecas externas).
- Python 3.10 ou mais novo, no Windows.
- Textos da interface e mensagens de erro em português do Brasil.
- Mudanças pequenas e focadas, no estilo do código ao redor.
- Testes não chamam IA de verdade nem usam a rede: use simulações.
- Mudança que afete permissões, o servidor HTTP, anexos ou execução de comandos precisa de teste e de explicação no pull request.
- Atualize a documentação ([README](README.md), [README em inglês](README.en.md), [referência](docs/referencia.md)) e o [CHANGELOG](CHANGELOG.md) quando o comportamento mudar.
- Não inclua dados pessoais, arquivos de `data/`, `.env` nem imagens com conversas reais.

Ao contribuir, você concorda que a sua contribuição seja distribuída sob a [licença MIT](LICENSE).
