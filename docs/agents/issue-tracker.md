# GitHub Issues

Use `gh` para ler e publicar specs e tickets em `LucasAlexSant/hacka-direito`. Confira o destino com `gh repo view --json nameWithOwner` antes da primeira publicação da sessão.

- Publique com `gh issue create --title "<título>" --body-file <arquivo>`.
- Leia com `gh issue view <n> --json number,title,body,labels,comments`.
- Liste com `gh issue list --state open`, usando `--label` conforme a triagem.
- Altere rótulos com `gh issue edit <n> --add-label "<rótulo>"` ou `--remove-label "<rótulo>"`.
- Comente com `gh issue comment <n> --body-file <arquivo>`. Para encerrar um ticket, publique a explicação e execute `gh issue close <n>`.

## Sub-issues e dependências

- Vincule o filho com `gh issue create --parent <pai>` ou `gh issue edit <pai> --add-sub-issue <filho>`. Se o tracker não oferecer sub-issues, use `Part of #<pai>` no início do corpo do filho.
- Registre bloqueios com `gh issue create --blocked-by <n>,<n>` ou `gh issue edit <filho> --add-blocked-by <bloqueador>`. Se o tracker não oferecer dependências, use `Blocked by: #<n>, #<n>` no início do corpo.
- Consulte o total de bloqueadores abertos com `gh api 'repos/{owner}/{repo}/issues/<n>' --jq .issue_dependencies_summary.blocked_by`. O ticket fica disponível quando todos os bloqueadores forem encerrados.

## Pull requests

**PRs as a request surface: no.**

Quando a flag estiver ativa, aplique a mesma triagem a PRs externos. Leia com `gh pr view <n>`, `gh pr view <n> --comments` e `gh pr diff <n>`. Use `gh pr comment`, `gh pr edit` e `gh pr close` para atualizar o PR. Para resolver uma referência como `#42`, consulte o PR e depois a issue, se necessário.

## Wayfinder

- Use uma issue com o rótulo `wayfinder:map` para o mapa.
- Vincule os tickets como sub-issues e rotule cada um com `wayfinder:<tipo>` (`research`, `prototype`, `grilling` ou `task`).
- Escolha o primeiro ticket aberto, sem responsável e sem bloqueadores abertos, na ordem do mapa.
- Assuma o ticket com `gh issue edit <n> --add-assignee @me`. Publique a resposta, encerre o ticket e acrescente ao mapa um resumo com o link da decisão.
