# Implantação na AWS (EC2)

Uma instância EC2 roda tudo com Docker Compose:

```
Internet ──80/443──▶ caddy (HTTPS automático) ──▶ api :8000 (FastAPI + interface + Swagger, 1 processo)
                                                   ├─ volume lexgraph-state  → banco SQLite (estado da aplicação)
                                                   └─ data/acervo/leis.duckdb → acervo normativo, só leitura
```

Não há banco externo, fila nem serviço gerenciado. Um único script, [deploy.sh](deploy.sh), faz todo o trabalho:

1. instala o Docker;
2. cria o `.env` com um segredo de sessão aleatório;
3. baixa o acervo normativo (~1 GB);
4. constrói a imagem e sobe os contêineres;
5. emite o certificado HTTPS e confere se a aplicação responde.

Há duas formas de subir. A **A** não exige SSH nem configuração manual da instância.

## Antes de tudo: o acervo (uma vez, por quem tem o arquivo)

O banco do acervo (`data/leis.duckdb`, ~1 GB) não vai para o Git. O deploy o baixa da release `acervo` do GitHub. Quem tem o arquivo publica com:

```powershell
powershell -ExecutionPolicy Bypass -File .\deploy\ec2\publicar-acervo.ps1
```

O script compacta o banco e o envia para `https://github.com/LucasAlexSant/hacka-direito/releases/download/acervo/leis.duckdb.tar.gz`. Ele exige o `gh` autenticado com permissão de escrita no repositório. Sem a release, a aplicação sobe normalmente, mas sem o acervo. A seção [Acervo](#acervo) mostra como colocá-lo depois.

## Opção A: CloudFormation (sem SSH)

1. No console da AWS, escolha a região (ex.: `us-east-1` ou `sa-east-1`) e abra o **CloudFormation**.
2. Clique em **Create stack → With new resources (standard)**.
3. Escolha **Upload a template file** e envie [deploy/ec2/cloudformation.yaml](cloudformation.yaml).
4. Dê um nome à pilha, ex.: `lexgraph`. Em **ChaveNeuralake**, cole a `NEURALAKE_API_KEY`. Os demais parâmetros podem ficar no padrão.
5. Avance até o fim. Marque **I acknowledge that AWS CloudFormation might create IAM resources** e clique em **Submit**.
6. Em uns 2 minutos a pilha chega a `CREATE_COMPLETE`. A aba **Outputs** mostra o **Endereco** (`https://<ip-com-traços>.sslip.io`).
7. A aplicação leva **8 a 15 minutos** para responder. Nesse tempo a instância instala o Docker, baixa o acervo e constrói a imagem.
   Para acompanhar, abra o link **Terminal** dos Outputs (Session Manager) e rode:
   ```bash
   sudo tail -f /var/log/lexgraph-deploy.log    # termina com "LEXGRAPH PRONTO"
   ```

A pilha cria um security group (80 e 443 abertos), um Elastic IP, um papel IAM para o Session Manager e uma instância `t3.large` com Ubuntu 24.04 e 40 GB de disco. O clone fica em `/opt/lexgraph`.

Requisito: a região precisa ter a **VPC padrão** (default VPC). Toda conta tem uma, a menos que alguém a tenha apagado.

## Opção B: EC2 manual + script

1. No console da AWS, abra **EC2 → Launch instance** e preencha:
   - **AMI**: Ubuntu Server 24.04 LTS (x86).
   - **Tipo**: `t3.large`.
   - **Key pair**: crie um par ou use um existente.
   - **Storage**: 40 GB gp3.
   - **Network settings**: marque *Allow SSH* (de *My IP*), *Allow HTTPS* e *Allow HTTP* (de *Anywhere*).
2. (Recomendado) Em **Elastic IPs**, aloque um IP e associe-o à instância **antes** do passo 4. O endereço HTTPS é derivado do IP, e sem Elastic IP ele muda quando a instância é parada e iniciada.
3. Conecte pelo SSH:
   ```bash
   ssh -i chave.pem ubuntu@IP-DA-INSTANCIA
   ```
   No Windows, se o SSH reclamar das permissões da chave, ajuste-as antes:
   ```powershell
   icacls chave.pem /inheritance:r /grant:r "$($env:USERNAME):R"
   ```
4. Clone o repositório e rode o deploy:
   ```bash
   git clone https://github.com/LucasAlexSant/hacka-direito.git
   cd hacka-direito
   bash deploy/ec2/deploy.sh
   ```
   O script pede a `NEURALAKE_API_KEY`; Enter sobe sem IA. Em uns 10 minutos ele imprime o endereço:
   ```
   LexGraph no ar: https://3-90-12-7.sslip.io
   ```

## Depois de no ar

Rode estes comandos na pasta do clone: `~/hacka-direito` na opção B, `/opt/lexgraph` na opção A.

| Comando | O que faz |
| --- | --- |
| `bash deploy/ec2/deploy.sh atualizar` | `git pull` e sobe de novo. O estado, o acervo e o `.env` ficam. |
| `bash deploy/ec2/deploy.sh` | Aplica mudanças do `.env` e reconstrói a imagem. |
| `bash deploy/ec2/deploy.sh status` | Mostra os contêineres e a saúde de cada um. |
| `bash deploy/ec2/deploy.sh logs` | Mostra os registros ao vivo. Para um serviço só: `logs api` ou `logs caddy`. |
| `bash deploy/ec2/deploy.sh backup` | Copia o banco SQLite para `backups/`. |
| `bash deploy/ec2/deploy.sh reiniciar` | Reinicia os contêineres. |
| `bash deploy/ec2/deploy.sh parar` | Derruba os contêineres e mantém os dados. |

Para mudar a configuração (chaves, provedores, domínio), edite o `.env` com `sudo nano .env` e rode `bash deploy/ec2/deploy.sh`. Os comentários do próprio arquivo explicam cada variável. Para gerar o `.env` do zero, apague-o e rode o deploy.

## HTTPS

- **Padrão:** o domínio é `<ip-com-traços>.sslip.io`. Esse serviço público de DNS resolve o nome para o próprio IP, e o Caddy emite o certificado Let's Encrypt sozinho. Se o certificado não sair em 3 minutos, o deploy volta para HTTP no IP e avisa. A causa mais comum é a porta 80 ou 443 fechada no security group.
- **Domínio próprio:** crie um registro `A` apontando para o IP. Depois ponha `DOMINIO=app.exemplo.com` no `.env` e rode o deploy.
- **Só HTTP:** deixe `DOMINIO=` vazio e rode o deploy. Ou rode o primeiro deploy com `HTTPS=0 bash deploy/ec2/deploy.sh`. Em HTTP, o navegador bloqueia a área de transferência, e o botão de copiar a resposta da análise não funciona.

## Acervo

O deploy procura o acervo nesta ordem:

1. `data/acervo/leis.duckdb` já existe: usa o arquivo.
2. Existe `data/leis.duckdb`: move para `data/acervo/`.
3. Nenhum dos dois: baixa de `ACERVO_URL` (padrão: a release `acervo`). `ACERVO=0` pula o download.

Sem a release, copie o arquivo da sua máquina para o servidor e rode o deploy de novo (opção B):

```powershell
scp -i chave.pem data\leis.duckdb ubuntu@IP-DA-INSTANCIA:~/hacka-direito/data/
```
```bash
bash deploy/ec2/deploy.sh
```

Outro endereço também serve, ex.: uma URL pré-assinada do S3. Aceita `.tar.gz`, `.gz` ou o `.duckdb` puro:

```bash
ACERVO_URL='https://...' bash deploy/ec2/deploy.sh
```

Gerar o acervo no próprio servidor não é recomendado: o download tem alguns GB e a construção leva uns 25 minutos. Sem o acervo, a aplicação funciona, mas o grafo não traz a legislação.

## Problemas comuns

- **A página não abre.** Confira as portas 80 e 443 no security group. Depois rode `bash deploy/ec2/deploy.sh status` e veja se `api` está `healthy` e `caddy` está `Up`.
- **`[erro] Os contêineres não subiram`.** Rode `bash deploy/ec2/deploy.sh logs api`. O erro do Python aparece no fim.
- **A IA aparece como indisponível.** No `.env`, preencha `NEURALAKE_API_KEY` e ponha `neuralake` em `LEXGRAPH_APPROVED_PROVIDERS`. Depois rode o deploy.
- **O IP mudou** (instância parada e iniciada sem Elastic IP). Troque o `DOMINIO` no `.env` pelo novo `<ip-com-traços>.sslip.io` e rode o deploy.
- **O disco encheu de imagens antigas.** Rode `sudo docker image prune -af`. Os dados ficam em volumes e não são apagados.
- **Opção A não respondeu depois de 15 minutos.** Veja o fim de `/var/log/lexgraph-deploy.log` pelo Terminal (Session Manager).

## Segurança e custo

- O login por perfil simulado está ligado (`LEXGRAPH_DEMO_LOGIN=1`). **Qualquer pessoa com o endereço entra com qualquer perfil.** Use só dados fictícios.
- Para restringir o acesso, limite a porta 443 aos IPs conhecidos no security group. A porta 80 precisa continuar aberta para o certificado ser emitido e renovado.
- O `.env` guarda as chaves e já está no `.gitignore`. Não o envie para o repositório.
- Na opção A, a chave NeuraLake fica no *user data* da instância, visível para quem tem acesso à EC2 na conta. Troque a chave depois do evento.
- Custo aproximado de uma `t3.large`: US$ 0,08/h em `us-east-1` (uns US$ 2 por dia), mais o disco e o IP público. Em `sa-east-1` sai mais caro.
- Para encerrar, faça antes um `backup` e copie o arquivo. Depois, na opção A, apague a pilha (**CloudFormation → Delete**); na opção B, use **Terminate** na instância e libere o Elastic IP. Os dois caminhos apagam o estado da aplicação.
