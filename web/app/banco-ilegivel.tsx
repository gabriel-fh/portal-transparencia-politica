// A tela quando o portal nao consegue ler o banco, e a instrucao que destrava CADA estado.
//
// Ruling 124, e o defeito que o gerou: a versao anterior dizia sempre "se o banco e novo, rode
// `python -m portal.cli migrate`". Com o Postgres de pe e o BANCO nao criado, que e o primeiro
// estado que um operador encontra, obedecer nao sai do lugar: `migrate` morre com o mesmo erro
// (`database "x" does not exist`), com rastro de pilha cru, e o banco continua nao existindo. Os
// tres estados tem causas diferentes e comandos diferentes, e o `code` do Postgres os separa:
//
//   3D000  o servidor responde e o BANCO nao existe        -> criar o banco, depois migrar
//   42P01  o banco existe e a TABELA nao existe             -> migrar
//   sem code (ECONNREFUSED, AggregateError)                 -> subir o Postgres
//
// Cada ramo foi executado no estado em que a frase e impressa, e o relatorio mostra o antes e o
// depois.

function codigo(erro: unknown): string | null {
  if (erro && typeof erro === "object" && "code" in erro) {
    const c = (erro as { code?: unknown }).code;
    if (typeof c === "string") return c;
  }
  return null;
}

function nomeDoBanco(): string {
  const dsn = process.env.PORTAL_PG_DSN ?? "postgresql://portal:portal@localhost:5432/portal";
  try {
    return new URL(dsn).pathname.replace(/^\//, "") || "portal";
  } catch {
    return "portal";
  }
}

export default function BancoIlegivel({ erro }: { erro: unknown }) {
  const code = codigo(erro);
  const banco = nomeDoBanco();
  const mensagem = erro instanceof Error ? erro.message : String(erro);

  return (
    <div className="aviso">
      <p>
        O portal não conseguiu ler o banco em que foi apontado. A causa que o banco deu:{" "}
        <code>{mensagem}</code>
      </p>

      {code === "3D000" ? (
        <p>
          O servidor respondeu e o banco <code>{banco}</code> não existe. Este repositório sobe o
          Postgres com <code>docker compose up -d</code>, que já cria o banco <code>portal</code>.
          Se a sua variável <code>PORTAL_PG_DSN</code> aponta para outro nome, crie esse banco
          antes (<code>create database {banco}</code>). Só depois{" "}
          <code>python -m portal.cli migrate</code> tem onde rodar: antes disso ele morre com este
          mesmo erro.
        </p>
      ) : code === "42P01" ? (
        <p>
          O banco <code>{banco}</code> existe e está sem as tabelas:{" "}
          <code>python -m portal.cli migrate</code> cria o schema inteiro. Ele lê a mesma variável
          que o portal, <code>PORTAL_PG_DSN</code>.
        </p>
      ) : code ? (
        // O BANCO RESPONDEU E RECUSOU A CONSULTA. Este ramo existe porque o "senao" abaixo era o
        // de tudo: qualquer erro com `code` que nao fosse 3D000 nem 42P01 (por exemplo `22003`,
        // valor fora da faixa do bigint) saia como falha de conexao, mandando subir um servidor
        // que estava de pe e renderizando, no rodape da mesma pagina, dado vindo dele. Instrucao
        // que nao sabe a causa nao deve afirmar qual e.
        <p>
          O servidor Postgres respondeu e recusou a consulta, com o código <code>{code}</code>.
          Isso não é o banco fora do ar nem schema faltando: é a consulta que o portal enviou. A
          variável em uso é <code>PORTAL_PG_DSN</code>, apontando para o banco <code>{banco}</code>.
        </p>
      ) : (
        <p>
          O portal não conseguiu falar com o servidor Postgres, e o erro não traz código do banco.
          Neste repositório ele sobe com <code>docker compose up -d</code>; depois,{" "}
          <code>python -m portal.cli migrate</code> cria o schema. As duas coisas leem a mesma
          variável que o portal, <code>PORTAL_PG_DSN</code>, que agora aponta para o banco{" "}
          <code>{banco}</code>.
        </p>
      )}
    </div>
  );
}
