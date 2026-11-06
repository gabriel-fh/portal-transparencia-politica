import { frescor, recursosQuebrados } from "@/lib/queries";

// O rodape responde tres perguntas que o leitor faria depois de ler qualquer numero da tela:
//   1. de quando e a ultima copia de cada fonte (`atualizado em`);
//   2. de quando e a copia que o NUCLEO esta usando, que e outra data e pode estar atras (a coleta
//      pode ter rodado sem a carga rodar, e ai a tela mostra numero mais velho do que a data da
//      coleta sugere). Auditar isso exigia SQL a mao ate esta tarefa;
//   3. o que esta quebrado AGORA, por recurso, com a classe da excecao, que e o que separa fonte
//      fora do ar (condicao esperada) de corpo ruim ou defeito nosso.
//
// As consultas vem de `vw_freshness_fonte` e `vw_coleta_falha_por_recurso`, as MESMAS que o
// `cli freshness` le: o frescor tem uma definicao so, no banco, e nao uma por linguagem.
export default async function Rodape() {
  let fontes, quebrados;
  try {
    [fontes, quebrados] = await Promise.all([frescor(), recursosQuebrados()]);
  } catch {
    // Banco fora do ar nao pode derrubar a pagina inteira: o rodape diz que nao sabe, e o que o
    // leitor ja carregou continua legivel.
    return (
      <footer className="rodape">
        <div className="rodape-interno" data-testid="freshness">
          <p>Não foi possível ler o frescor das fontes agora: o portal não conseguiu falar com o banco.</p>
        </div>
      </footer>
    );
  }

  return (
    <footer className="rodape">
      <div className="rodape-interno" data-testid="freshness">
        <strong>De quando é o que você está lendo</strong>
        {fontes.length === 0 ? (
          <p>
            Nenhuma fonte coletada: o portal não sabe nada ainda.{" "}
            <code>python -m portal.cli freshness</code> diz o que o portal já sabe e o que falta, e
            nomeia o próximo comando a rodar.
          </p>
        ) : (
          <table>
            <thead>
              <tr>
                <th>fonte</th>
                <th>última cópia válida</th>
                <th>cópia que o núcleo usa</th>
                <th>estado</th>
              </tr>
            </thead>
            <tbody>
              {fontes.map((f) => (
                <tr key={f.fonte}>
                  <td>{f.fonte}</td>
                  <td>
                    {f.atualizado_em
                      ? `atualizado em ${f.atualizado_em} UTC`
                      : "nunca produziu cópia válida"}
                    <div className="nota">
                      {f.recursos} recurso(s), {f.ok} ok, {f.parcial} parcial, {f.erro} com erro
                    </div>
                  </td>
                  <td>
                    {f.nucleo_em
                      ? `o núcleo usa a cópia de ${f.nucleo_em} UTC`
                      : "nenhuma cópia desta fonte chegou ao núcleo"}
                    {f.nucleo_atrasado && (
                      <div className="nota" data-testid="nucleo-atrasado">
                        a coleta é mais nova que a carga: o que está na tela ainda é a cópia
                        anterior desta fonte
                      </div>
                    )}
                  </td>
                  <td>
                    {f.caindo ? (
                      <span className="cinza">
                        caindo agora, desde {f.ultimo_erro} UTC: {f.ultimo_erro_msg}
                      </span>
                    ) : f.ultimo_erro ? (
                      <>
                        em pé. Último erro em {f.ultimo_erro} UTC, antes da última cópia válida
                        (o erro não é apagado por sucesso posterior, de propósito)
                      </>
                    ) : (
                      "em pé, sem erro registrado"
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {quebrados.length > 0 && (
          <>
            <p className="nota" style={{ marginTop: ".8rem" }}>
              Recurso sem cópia válida depois do erro ({quebrados.length}). A classe diz se o
              operador espera ou investiga: FonteIndisponivel é condição esperada; qualquer outra é
              corpo que chegou inteiro e não presta, ou defeito nosso.
            </p>
            <ul className="lista">
              {quebrados.map((q) => (
                <li key={`${q.fonte}/${q.recurso}`}>
                  <span className="cinza">{q.erro_classe ?? "classe não registrada"}</span>{" "}
                  {q.fonte}/{q.recurso}, em {q.quando} UTC
                  <div className="nota">{q.erro_msg}</div>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
    </footer>
  );
}
