// Texto de tela: rotulos e as frases que dizem o que o dado NAO sustenta.
//
// Nenhuma frase aqui inventa informacao. Quando a fonte nao publica um campo, a frase diz isso
// sobre a FONTE, nunca sobre a pessoa: zero e afirmacao sobre a pessoa, ausencia de fonte e
// afirmacao sobre o dado, e confundir as duas difama alguem nomeado.

/** Cargos cuja presenca este portal tem fonte para publicar. Hoje e um so, e a razao esta na
 *  migracao 022: a Camara publica `eventosPresencaDeputados`, e o Senado nao tem fonte de evento
 *  nem de presenca neste projeto. Vereador nao tem nenhuma: a fonte municipal nao existe aqui. */
export const CARGOS_COM_PRESENCA = new Set(["deputado_federal"]);

const CARGOS: Record<string, [string, string]> = {
  deputado_federal: ["Deputado federal", "Deputada federal"],
  deputado_estadual: ["Deputado estadual", "Deputada estadual"],
  deputado_distrital: ["Deputado distrital", "Deputada distrital"],
  senador: ["Senador", "Senadora"],
  vereador: ["Vereador", "Vereadora"],
  prefeito: ["Prefeito", "Prefeita"],
  vice_prefeito: ["Vice-prefeito", "Vice-prefeita"],
  governador: ["Governador", "Governadora"],
  vice_governador: ["Vice-governador", "Vice-governadora"],
  presidente: ["Presidente", "Presidente"],
  vice_presidente: ["Vice-presidente", "Vice-presidente"],
};

/** O rotulo do cargo. O genero vem de `pessoa.sexo`, que e campo da fonte: sem ele, fica o
 *  masculino, que e como a propria fonte nomeia o cargo. */
export function cargo(chave: string | null | undefined, sexo?: string | null): string {
  if (!chave) return "Cargo não informado";
  const normal = chave.trim().toLowerCase().replace(/[\s-]+/g, "_");
  const par = CARGOS[normal];
  if (par) return sexo === "F" ? par[1] : par[0];
  // Cargo que a tabela nao conhece aparece como a fonte o escreve, e nao some.
  const limpo = chave.trim().toLowerCase().replace(/_/g, " ");
  return limpo.charAt(0).toUpperCase() + limpo.slice(1);
}

export function numero(n: number, singular: string, plural: string): string {
  return `${n} ${n === 1 ? singular : plural}`;
}

/** A linha de presenca, com as PARTES e nenhuma taxa.
 *
 *  O comentario de `vw_presenca_plenario` proibe o percentual, e o caso que proibe esta medido: 2
 *  presencas em 2 sessoes SEGUIDAS dao taxa aparente de 100% e nao dizem nada sobre a pessoa; 2
 *  presencas em 98 sessoes nao sao 98% de falta, porque o periodo inferido dos registros nao e a
 *  janela de exercicio. A linha e lida nas duas direcoes de proposito: o periodo contra o ano. */
export function linhaDePresenca(p: {
  presencas: number; sessoes_no_periodo: number; sessoes_no_ano: number;
}): string {
  return `${numero(p.presencas, "presença", "presenças")}, `
    + `período de ${numero(p.sessoes_no_periodo, "sessão", "sessões")}, `
    + `de ${p.sessoes_no_ano} no ano`;
}
