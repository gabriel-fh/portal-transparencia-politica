// Os identificadores da fixture, num lugar so. Os mesmos numeros estao em `fixture.sql`, com o
// caso de cada um declarado la. `NOME_*` existe para o teste falhar APONTANDO a causa se a fixture
// mudar de id: sem isso, uma troca silenciosa deixaria o teste verde contra a pessoa errada.
export const ID_DEPUTADO = 1;          // deputada federal, fundida com o cadastro do Senado
export const ID_ABSORVIDA = 2;         // a linha que a 1 absorveu; continua existindo
export const ID_VEREADOR = 3;          // cargo sem fonte de presenca neste portal
export const ID_SUPLENTE = 4;          // mandato e zero presenca: nao assumiu
export const ID_NAO_UNIFICA = 5;       // mesmo cpf_hash da 6, e nunca funde (identificador humano)
export const ID_DUAS_PRESENCAS = 7;    // 2 presencas em 2 sessoes seguidas: 100% aparente

export const NOME_DEPUTADO = "ANDRADINA LIMA";
export const NOME_VEREADOR = "CARMEN MACHADO";
export const NOME_SUPLENTE = "DIOGENES SAMPAIO";
export const NOME_DUAS_PRESENCAS = "FLORISBELA AMARAL";
