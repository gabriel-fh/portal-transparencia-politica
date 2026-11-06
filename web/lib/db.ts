import { Pool } from "pg";

// Conexao do portal ao Postgres. A MESMA variavel que o `cli` usa (`PORTAL_PG_DSN`), para o
// operador nao ter duas verdades sobre qual banco o portal esta lendo.
const DSN = process.env.PORTAL_PG_DSN ?? "postgresql://portal:portal@localhost:5432/portal";

// O portal SO LE. A conexao e aberta com a transacao em modo somente leitura, e isso nao e
// cosmetica: um `insert` que chegasse aqui por descuido (ou por injecao que escapasse do
// parametrizado) seria recusado pelo banco, e nao pela nossa boa intencao.
declare global {
  // eslint-disable-next-line no-var
  var __portalPool: Pool | undefined;
}

function pool(): Pool {
  if (!globalThis.__portalPool) {
    globalThis.__portalPool = new Pool({
      connectionString: DSN,
      max: 4,
      // Fuso da sessao em UTC junto com o somente-leitura: toda data que o portal mostra sai de
      // `at time zone 'UTC'` nas consultas, e com a sessao em outro fuso um `timestamptz` que
      // escapasse do to_char sairia deslocado. Com a maquina em UTC-3, derivar data da hora local
      // gravava carimbo 24 horas errado entre 21h e meia-noite (medido na camada de coleta): a tela
      // le exatamente aqueles carimbos.
      options: "-c default_transaction_read_only=on -c timezone=UTC",
      statement_timeout: 15_000,
    });
  }
  return globalThis.__portalPool;
}

export async function consultar<T = Record<string, unknown>>(
  sql: string,
  parametros: unknown[] = [],
): Promise<T[]> {
  const r = await pool().query(sql, parametros);
  return r.rows as T[];
}

export async function consultarUm<T = Record<string, unknown>>(
  sql: string,
  parametros: unknown[] = [],
): Promise<T | null> {
  const linhas = await consultar<T>(sql, parametros);
  return linhas[0] ?? null;
}
