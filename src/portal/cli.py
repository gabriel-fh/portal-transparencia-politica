"""Linha de comando do portal: as portas que faltavam.

Dez tarefas construiram coletor, carregador, resolucao de identidade e fusao, e NADA em `src/` os
chamava (Ruling 108). Consequencia medida: tudo que ficou "nao medido" nas dez tarefas ficou porque
nao havia como rodar. Este arquivo e o entrypoint, e os cinco comandos sao as cinco portas:

    migrate     aplica as migracoes pendentes (sem ele nenhum outro comando roda em banco novo)
    collect     coleta a base (casas, legislaturas, blocos), um ano da Camara, ou as fontes do
                Senado que dependem do banco ou de uma janela
    load        transforma o bruto em nucleo, na ordem das dependencias. NAO toca a rede
    backfill    coleta as eras do TSE, retomavel, e carrega
    identity    resolve identidade, diagnostica e repara a invariante, e funde pessoas
    freshness   o que o portal sabe e o que ele NAO sabe, com numero, por fonte

`freshness` e o comando que responde a pergunta que o projeto nao sabia responder, e os outros
quatro existem para que haja o que ele leia.

Codigo de saida: 0 sucesso, 1 a rodada terminou com corpo ruim, lacuna acionavel ou banco
inconsistente, 2 uso errado.

FONTE FORA DO AR SAI 0, e isso e Ruling 112, nao descuido. Ela e condicao esperada, a `freshness` ja
a publica com o motivo, e usa-la para reprovar a rodada fazia um 503 do Senado indistinguivel de um
zip truncado. Falha de QUALQUER outra classe sai 1, porque ai e corpo ruim ou defeito nosso e o
operador precisa saber sem ler o log. Quem quer reprovar tambem por fonte caindo roda
`freshness --exigir-tudo-ok`, ou `backfill --exigir-tudo-ok`, que encadeia o mesmo portao no fim da
rodada (Ruling 117).

O PORTAO (`--exigir-tudo-ok`, nos dois comandos) decide POR RECURSO, nao por fonte: ele reprova por
fonte caindo, por fonte sem copia valida nenhuma, por RECURSO quebrado agora (de qualquer classe) e
por lacuna acionavel. Saida 0 dele significa "o portal sabe o que devia saber", e e essa leitura que
torna a captura larga do Ruling 112 segura.
"""
import argparse
import sys
from collections.abc import Callable
from datetime import date

import psycopg

from portal import db
from portal.pipeline import backfill

COMANDOS = ("migrate", "collect", "load", "backfill", "identity", "freshness")

# Teto de linhas das listas do relatorio. A saida e para terminal: 19 eras do TSE fora do ar dao 19
# recursos quebrados, e o resto do relatorio nao pode sair da tela por causa disso. O total continua
# impresso, e a lista inteira vive em `coleta`.
LIMITE_DE_LINHAS = 20


def _tabela(cabecalho: list[str], linhas: list[list[str]]) -> str:
    """Tabela de largura fixa, sem dependencia: a saida e para terminal, nao para parser."""
    larguras = [max(len(cabecalho[i]), *(len(linha[i]) for linha in linhas)) if linhas
                else len(cabecalho[i]) for i in range(len(cabecalho))]
    def formatar(celulas):
        return "  ".join(c.ljust(larguras[i]) for i, c in enumerate(celulas)).rstrip()
    return "\n".join([formatar(cabecalho), formatar(["-" * w for w in larguras])]
                     + [formatar(linha) for linha in linhas])


def _instante(valor) -> str:
    return "nunca" if valor is None else valor.strftime("%Y-%m-%d %H:%M")


def _caindo(ultima_ok, ultimo_erro) -> bool:
    """A fonte esta caindo AGORA: tem erro, e nenhum sucesso posterior a ele.

    Nao e "tem erro": `ultimo_erro` nao e limpo por sucesso, de proposito (a instabilidade medida das
    fontes tem de ficar visivel). O que distingue "caiu um dia" de "esta caindo" e a comparacao.
    """
    if ultimo_erro is None:
        return False
    return ultima_ok is None or ultimo_erro > ultima_ok


def razoes_para_reprovar(conn) -> list[str]:
    """Por que o portao `--exigir-tudo-ok` reprova. Lista vazia = o portal sabe o que devia saber.

    Ruling 117: O PORTAO DECIDE POR RECURSO, e nao por fonte. A versao antiga olhava so
    `_caindo` (por fonte) e as lacunas acionaveis, e ignorava a secao `RECURSO QUEBRADO AGORA` que o
    Ruling 115 criou. Medido: `consulta_cand_2018` quebrado por `ShapeError` as 10h e
    `consulta_cand_2026` com copia valida as 11h, mesma fonte, davam portao 0 com o recurso quebrado
    impresso na tela logo acima. O comando IMPRIMIA O PROBLEMA E APROVAVA.

    No backfill isso e o caso normal e nao o excepcional: 19 eras sao 19 recursos de `tse_cdn`, e a
    rodada de amanha que colete 2026 com sucesso apagaria do portao o erro de 2018 que continua la.

    RECURSO QUEBRADO DE QUALQUER CLASSE REPROVA, inclusive `FonteIndisponivel`, e isto e mais largo
    do que o conserto que o revisor recomendou (so classe diferente de `FonteIndisponivel`). A razao
    e consistencia com o que o portao JA fazia: ele sempre reprovou por `fonte caindo`, que e
    exatamente a condicao de fonte fora do ar. Isentar fonte fora do ar POR RECURSO e continuar
    reprovando POR FONTE deixaria o portao mais fraco por recurso do que por fonte, e tiraria dele a
    unica leitura que torna o Ruling 112 seguro: saida 0 significa "o portal sabe o que devia saber".
    A classe fica na mensagem, que e onde ela serve: ela diz se o operador espera ou investiga.

    Isto NAO desfaz o Ruling 112: a rodada de `collect` e `backfill` continua saindo 0 com fonte fora
    do ar, porque a decisao dela e outra (nao abortar o resto). Quem quer a semantica estrita pede o
    portao, e e por isso que ele e uma bandeira e nao o padrao.
    """
    razoes = []
    linhas = db.freshness(conn)
    caindo = [linha[0] for linha in linhas if _caindo(linha[1], linha[2])]
    if caindo:
        razoes.append(f"{len(caindo)} fonte(s) caindo agora: {', '.join(caindo)}")
    sem_copia = [linha[0] for linha in linhas if linha[1] is None]
    if sem_copia:
        razoes.append(f"{len(sem_copia)} fonte(s) que nunca produziram copia valida: "
                      f"{', '.join(sem_copia)}")
    quebrados = db.falhas_por_recurso(conn)
    if quebrados:
        de_fonte = sum(1 for *_, classe, _ in quebrados if classe == "FonteIndisponivel")
        razoes.append(
            f"{len(quebrados)} recurso(s) quebrado(s) agora, {len(quebrados) - de_fonte} por corpo "
            f"ruim ou defeito nosso e {de_fonte} por fonte fora do ar: "
            f"{', '.join(f'{fonte}/{recurso}' for fonte, recurso, *_ in quebrados[:LIMITE_DE_LINHAS])}")
    acionaveis = [lacuna.o_que for lacuna in backfill.lacunas(conn) if lacuna.acionavel]
    if acionaveis:
        razoes.append(f"{len(acionaveis)} lacuna(s) acionavel(is): {'; '.join(acionaveis)}")
    return razoes


def _imprimir_portao(razoes: list[str]) -> int:
    """Imprime o veredito do portao e devolve o codigo de saida dele."""
    print()
    if not razoes:
        print("PORTAO (--exigir-tudo-ok): PASSOU. Nenhuma fonte caindo, nenhum recurso quebrado, "
              "nenhuma lacuna acionavel: o portal sabe o que devia saber.")
        return 0
    print(f"PORTAO (--exigir-tudo-ok): REPROVOU, por {len(razoes)} motivo(s):")
    for razao in razoes:
        print(f"  {razao}")
    return 1


def comando_freshness(conn, args) -> int:
    """O que o portal sabe e o que ele nao sabe, com numero, por fonte e por recurso."""
    linhas = db.freshness(conn)
    if not linhas:
        print("nenhuma fonte coletada: o portal nao sabe nada ainda")
        print("rode `collect` e `backfill` antes; `freshness` le o que eles gravaram")
        return 1 if args.exigir_tudo_ok else 0
    corpo = []
    caindo = []
    for fonte, ultima_ok, ultimo_erro, msg, recursos, ok, parcial, erro, registros in linhas:
        if _caindo(ultima_ok, ultimo_erro):
            caindo.append(fonte)
        corpo.append([fonte, _instante(ultima_ok), _instante(ultimo_erro), str(recursos),
                      str(ok), str(parcial), str(erro), f"{registros:,}".replace(",", "."),
                      (msg or "")[:60]])
    print(_tabela(["fonte", "ultima copia valida", "ultimo erro", "recursos", "ok", "parcial",
                   "erro", "registros", "motivo do ultimo erro"], corpo))
    print()
    print(f"{len(linhas)} fonte(s). `recursos` conta recursos distintos, nao linhas de coleta; "
          f"`registros` soma as linhas que chegaram.")
    if caindo:
        # "velho" se le em `ultima copia valida`; "caindo agora" e `ultimo erro` depois dela
        print(f"CAINDO AGORA ({len(caindo)}): {', '.join(caindo)}. O erro NAO e limpo por sucesso "
              f"posterior: estas sao as fontes cujo ultimo erro e mais novo que a ultima copia valida.")
    else:
        print("nenhuma fonte caindo agora.")
    sem_copia = [linha[0] for linha in linhas if linha[1] is None]
    if sem_copia:
        print(f"FONTE SEM COPIA VALIDA ({len(sem_copia)}): {', '.join(sem_copia)} nunca produziram "
              f"copia valida.")
    # Ruling 115: a tabela acima e por FONTE e guarda so o ultimo motivo. O backfill falha por
    # RECURSO (as 19 eras do TSE sao 19 recursos da mesma fonte), e e aqui que a classe da excecao
    # aparece, que e o que separa corpo ruim de defeito nosso sem abrir traceback.
    quebrados = db.falhas_por_recurso(conn)
    if quebrados:
        print()
        print(f"RECURSO QUEBRADO AGORA ({len(quebrados)}), sem copia valida depois do erro:")
        print(_tabela(["fonte", "recurso", "quando", "classe", "motivo"], [
            [fonte, recurso, _instante(quando), classe or "(antes da 028)", (msg or "")[:70]]
            for fonte, recurso, quando, classe, msg in quebrados[:LIMITE_DE_LINHAS]]))
        if len(quebrados) > LIMITE_DE_LINHAS:
            print(f"  ... e mais {len(quebrados) - LIMITE_DE_LINHAS} recurso(s); a lista inteira esta "
                  f"em `coleta` com status 'erro'")
        de_fonte = sum(1 for *_, classe, _ in quebrados if classe == "FonteIndisponivel")
        print(f"{de_fonte} de {len(quebrados)} e fonte fora do ar (condicao esperada); "
              f"{len(quebrados) - de_fonte} e corpo que chegou inteiro e nao presta, ou defeito nosso.")
    # O que `freshness` sozinha nao responde: faltou uma ETAPA? As duas lacunas acionaveis sao
    # silenciosas e caras (senador sem data de nascimento zera a fusao sem nada reclamar).
    faltando = backfill.lacunas(conn)
    print()
    if not faltando:
        print("O QUE O PORTAL NAO SABE: nenhuma lacuna conhecida.")
    else:
        print(f"O QUE O PORTAL NAO SABE ({len(faltando)}):")
        for lacuna in faltando:
            marca = "ACIONAVEL" if lacuna.acionavel else "DA FONTE "
            print(f"  {marca}  {lacuna.o_que}")
            print(f"             {lacuna.como_resolver}")
    # Achado 10: as colunas `unidades` e `falhas` da migracao 026 existem, pelo comentario dela, para
    # este relatorio dizer "a etapa parou com 1 de 9 fontes fora" sem reler `coleta`, e o relatorio
    # nunca as leu. E o complemento da lacuna: ela diz o que falta no NUCLEO, isto diz em que ponto
    # da COLETA a rodada parou, e por isso a proxima rodada vai tentar estas etapas de novo.
    paradas = backfill.etapas_paradas(conn)
    print()
    if not paradas:
        print("ETAPA DO BACKFILL PARADA: nenhuma (toda etapa tentada concluiu).")
    else:
        print(f"ETAPA DO BACKFILL PARADA ({len(paradas)}), que a proxima rodada tenta de novo:")
        print(_tabela(["era", "etapa", "unidades", "falhas", "ultima tentativa"], [
            [("base" if era == backfill.ERA_DA_BASE else str(era)), etapa, str(unidades),
             str(falhas), _instante(quando)]
            for era, etapa, unidades, falhas, quando in paradas[:LIMITE_DE_LINHAS]]))
        if len(paradas) > LIMITE_DE_LINHAS:
            print(f"  ... e mais {len(paradas) - LIMITE_DE_LINHAS} etapa(s); a lista inteira esta em "
                  f"`backfill_estado` com `concluida_em` nulo")
    return _imprimir_portao(razoes_para_reprovar(conn)) if args.exigir_tudo_ok else 0


def _imprimir_resumo_de_coleta(resumo: backfill.Resumo) -> int:
    """Imprime a rodada de coleta e devolve o codigo de saida, pela regra do Ruling 112.

    So `FonteIndisponivel` sai com 0: fonte fora do ar e condicao esperada, a `freshness` ja a
    publica e o operador nao precisa de codigo de saida para descobri-la. Falha de outra classe
    (corpo que chegou inteiro e nao presta, ou defeito nosso) sai nao zero, porque dessa o operador
    precisa saber sem ler o log inteiro.
    """
    print(f"eras percorridas: {len(resumo.eras_concluidas)} {resumo.eras_concluidas}")
    print(f"eras completas (nenhuma unidade caiu): {len(resumo.eras_completas)} {resumo.eras_completas}")
    if resumo.eras_sem_unidade:
        print(f"eras sem unidade nenhuma (a fonte nao publica o ano): {resumo.eras_sem_unidade}")
    print(f"unidades: {resumo.unidades_ok} com copia valida, {resumo.unidades_com_erro} com erro "
          f"({resumo.erros_de_fonte} por fonte fora do ar), "
          f"{resumo.etapas_saltadas} etapa(s) saltada(s) por ja estarem concluidas")
    for falha in resumo.falhas:
        print(f"  ERRO  {falha}")
    if resumo.unidades_com_erro and not resumo.erros_que_nao_sao_da_fonte:
        print("todas as falhas foram fonte fora do ar: condicao esperada, saida 0. O que o portal "
              "deixou de saber esta em `freshness`; use `freshness --exigir-tudo-ok` para reprovar.")
    return 1 if resumo.erros_que_nao_sao_da_fonte else 0


# As cinco portas de `collect`, na ordem em que o laco as testa. Nomes de atributo do `argparse`.
PORTAS_DE_COLETA = ("dependentes", "senado_votacoes", "senado_legislatura", "legislatura", "ano")


def _portas_pedidas(args) -> list[str]:
    """As portas que o operador pediu, com o nome da bandeira, na ordem da precedencia."""
    return [f"--{nome.replace('_', '-')}" for nome in PORTAS_DE_COLETA if getattr(args, nome)]


def comando_collect(conn, args) -> int:
    """Coleta a base (padrao), os anuais da Camara de anos dados, ou os dependentes da carga.

    UMA porta por rodada, e duas portas juntas sao RECUSADAS com codigo 2. O laco abaixo e uma cadeia
    de `elif` com precedencia, entao pedir duas fazia a segunda ser ignorada EM SILENCIO: o operador
    pedia duas coisas, recebia uma, nada reclamava e a saida era 0. E a familia que custou cinco
    defeitos a esta tarefa (mensagem que nao destrava, numero que ninguem le, porta que nao existe),
    e ela entraria na `main` por um `elif`.

    A recusa e EXPLICITA aqui, e nao um `add_mutually_exclusive_group` do `argparse`, por duas razoes
    medidas: o grupo diz "not allowed with argument" e NAO tem como dizer qual e a ordem certa, que e
    a metade util da mensagem; e ele recusa com `SystemExit(2)` de dentro do parser, o que quebraria a
    promessa de `main` de nunca levantar `SystemExit` para quem embute o cli.

    O conserto e RECUSAR, nao executar as duas: o defeito e o silencio, nao a limitacao.
    """
    pedidas = _portas_pedidas(args)
    if len(pedidas) > 1:
        print(f"uso errado: {', '.join(pedidas)} pedidas na mesma rodada, e `collect` abre UMA porta "
              f"por vez. Nenhuma coleta foi feita.")
        print("A ordem que funciona, porque cada passo depende do anterior estar no banco:")
        print("  1. `portal collect` (a base: cadastro das casas, legislaturas, blocos) e `portal load`")
        print("  2. `portal collect --legislatura N`, `--senado-legislatura N`, `--senado-votacoes "
              "INICIO FIM` ou `--ano N`, uma por vez, e `portal load` depois de cada")
        print("  3. `portal collect --dependentes` e `portal load`, POR ULTIMO: os recursos por "
              "parlamentar do Senado tem o codigo no nome, e o codigo so existe depois da carga")
        return 2
    with backfill.Clientes() as clientes:
        if args.dependentes:
            # ciclo coletar -> carregar -> COLETAR: os nomes destes recursos saem do banco
            etapas = backfill.unidades_dependentes(conn)
            if not etapas:
                print("nenhum parlamentar do Senado carregado ainda: rode `collect`, `load` e so "
                      "entao `collect --dependentes`")
                return 1
            resumo = backfill.executar(conn, clientes, eras=[backfill.ERA_DA_BASE],
                                       unidades=lambda _: etapas, refazer=args.refazer)
        elif args.senado_votacoes:
            # achado 8: a votacao do Senado nao tinha porta nenhuma, e a carga tem passo para ela
            # desde a Tarefa 9. A janela e conferida antes de a unidade existir.
            inicio, fim = args.senado_votacoes
            etapas = backfill.unidades_de_votacao_do_senado(inicio, fim)
            resumo = backfill.executar(conn, clientes, eras=[backfill.ERA_DA_BASE],
                                       unidades=lambda _: etapas, refazer=args.refazer)
        elif args.senado_legislatura:
            # achado 8: e o que cadastra o ex-senador que votou (Ruling 95)
            etapas = backfill.unidades_de_legislatura_do_senado(args.senado_legislatura)
            resumo = backfill.executar(conn, clientes, eras=[backfill.ERA_DA_BASE],
                                       unidades=lambda _: etapas, refazer=args.refazer)
        elif args.legislatura:
            # fecha a lacuna do Ruling 110: a etapa base traz so as duas legislaturas medidas
            etapas = backfill.unidades_de_legislatura(args.legislatura)
            resumo = backfill.executar(conn, clientes, eras=[backfill.ERA_DA_BASE],
                                       unidades=lambda _: etapas, refazer=args.refazer)
        elif args.ano:
            resumo = backfill.executar(
                conn, clientes, eras=args.ano,
                unidades=lambda ano: backfill.unidades_anuais_da_camara(ano), refazer=args.refazer)
            vazias = set(resumo.eras_sem_unidade)
            if vazias:
                print(f"anos sem arquivo anual publicado pela Camara: {sorted(vazias)} "
                      f"(a fonte publica de {backfill.camara.ANO_MINIMO_VOTOS} ao ano corrente)")
        else:
            resumo = backfill.coletar_base(conn, clientes, refazer=args.refazer)
    return _imprimir_resumo_de_coleta(resumo)


def comando_load(conn, args) -> int:
    """Transforma o bruto em nucleo. Nenhuma chamada de rede acontece aqui."""
    resumo = backfill.carregar_tudo(conn, parar_no_erro=not args.continuar)
    print(f"{resumo.coletas_carregadas} coleta(s) carregada(s)")
    for nome, linhas in sorted(resumo.linhas.items()):
        print(f"  {linhas:>9,} linhas  {nome}".replace(",", "."))
    for falha in resumo.falhas:
        print(f"  ERRO  {falha}")
    return 1 if resumo.falhas else 0


def comando_backfill(conn, args) -> int:
    """Coleta as eras (retomavel) e, por padrao, carrega o que coletou."""
    eras = args.era or None
    with backfill.Clientes() as clientes:
        if not args.sem_base:
            print("== base (cadastro das casas, legislaturas, blocos) ==")
            _imprimir_resumo_de_coleta(backfill.coletar_base(conn, clientes, refazer=args.refazer))
        print("== eras ==")
        resumo = backfill.executar(conn, clientes, eras=eras,
                                   unidades=lambda era: backfill.unidades_da_era(era),
                                   refazer=args.refazer)
    codigo = _imprimir_resumo_de_coleta(resumo)
    if args.sem_carga:
        print("carga nao feita (--sem-carga): rode `load` quando quiser transformar o bruto")
    else:
        print("== carga ==")
        codigo = max(codigo, comando_load(conn, args))
    if args.exigir_tudo_ok:
        # Ruling 117: um comando so com a semantica estrita, sem desfazer o 112. Sem a bandeira, uma
        # rodada em que TODAS as fontes cairam sai 0 (medido: 3 eras, 3 fontes fora, codigo 0), que e
        # a decisao do 112 e esta certa para "nao abortar o resto"; so que um cron que rode apenas
        # `backfill` ficaria verde com o portal sem aprender nada. Com a bandeira, o mesmo comando
        # responde "o portal sabe o que devia saber?", pelo MESMO leitor do `freshness`.
        print("== portao ==")
        codigo = max(codigo, _imprimir_portao(razoes_para_reprovar(conn)))
    return codigo


def _resolver_identidade(conn, args) -> int:
    codigo = 0
    for sistema in args.sistema:
        resumo = backfill.rodar_identidade(conn, sistema, args.ano, reparar=False)
        total = resumo.aceites + resumo.fila + resumo.rejeicoes + resumo.sem_candidato \
            + resumo.ja_decididos + resumo.reprovados
        taxa = f"{100 * resumo.aceites / total:.1f}%" if total else "sem registro"
        print(f"{sistema} x TSE {args.ano}: {resumo.aceites} aceite(s) de {total} registro(s) "
              f"({taxa}), {resumo.fila} para a fila, {resumo.rejeicoes} rejeicao(oes), "
              f"{resumo.sem_candidato} sem candidato, {resumo.ja_decididos} ja decidido(s) por "
              f"humano, {resumo.reprovados} reprovado(s)")
        print(f"  {resumo.itens_de_fila} par(es) pendente(s) na fila agora; "
              f"{resumo.escopo_nao_casado} id(s) do escopo sem registro no sistema")
        if resumo.escopo_nao_casado:
            # Ruling 76: este numero e o sinal de que as duas fontes sairam de sincronia
            print("  ATENCAO: escopo nao casado diferente de zero significa que quem chamou e o "
                  "banco discordam (deputado que saiu, id errado)")
            codigo = 1
    return codigo


DECISOES_ATIVAS = "select count(*) from identidade_decisao where estado = 'ativa'"


def _explicar_fusao_zero(conn) -> None:
    """Diz o que o zero da fusao SIGNIFICA, e e o ultimo lugar onde ele aparecia sem contexto.

    Este zero custou dez tarefas a este projeto: a fusao da base real devolvia 0, foi lido como
    "nao ha o que fundir" e registrado como "a Tarefa 8b nao resolve o problema", e era AUSENCIA DE
    ENTRADA, nao ausencia de caso. A entrada da fusao e `identidade_decisao` no estado `ativa`, e
    quem a produz e a resolucao.

    As duas naturezas do zero sao distinguiveis com UMA consulta, e por isso nao ha razao para
    imprimir o numero sem ela: sem decisao ativa o zero e de entrada, com decisao ativa ele e de
    caso. Imprimir so o numero deixa a leitura por conta de quem le, e ja sabemos qual leitura sai.
    """
    ativas = conn.execute(DECISOES_ATIVAS).fetchone()[0]
    if ativas == 0:
        print("ESTE ZERO E AUSENCIA DE ENTRADA, NAO AUSENCIA DE CASO: ha 0 decisao(oes) de "
              "identidade no estado `ativa` no banco, e e delas que a fusao sai.")
        print("  Quem produz a entrada e a resolucao: rode `portal identity --ano N` com o ano do "
              "TSE (ou `portal identity --ano N --fusao`, que faz as duas na ordem) e so entao "
              "espere numero diferente de zero aqui.")
    else:
        print(f"este zero e de CASO, e nao de entrada: ha {ativas} decisao(oes) `ativa`(s) no banco "
              f"e nenhum `cpf_hash` provado por DUAS pessoas distintas, que e o que a fusao exige.")


def _fundir(conn) -> int:
    resumo = backfill.rodar_fusao(conn)
    print(f"fusao: {resumo.fundidas} pessoa(s) fundida(s), {resumo.recusadas} recusa(s)")
    if resumo.fundidas == 0 and resumo.recusadas == 0:
        _explicar_fusao_zero(conn)
    for tabela, movidos in sorted(resumo.movidos.items()):
        if movidos:
            print(f"  {movidos:>7} linhas movidas  {tabela}")
    # a recusa NAO e persistida: o numero morre com o processo, entao ele e impresso inteiro
    for recusa in resumo.recusas:
        print(f"  RECUSA  {recusa}")
    print("as recusas acima nao estao no banco: elas so existem nesta saida")
    return 1 if resumo.recusadas else 0


def comando_identity(conn, args) -> int:
    """Diagnostica, repara, resolve identidade e funde pessoas, NESTA ordem.

    A ORDEM E LOAD-BEARING, nao arrumacao. A fusao consome `identidade_decisao` com estado `ativa`,
    e quem produz essa entrada e a resolucao. O codigo tinha um `return` no ramo `--fusao` ANTES do
    laco da resolucao, entao `identity --ano N --fusao`, que e o comando natural para "resolve e
    funde", fundia SEM resolver, imprimia "fusao: 0 pessoa(s) fundida(s)" e saia 0. Medido:
    `rodar_identidade` chamado 0 vez(es), codigo de saida 0.

    Por que isso e grave e nao cosmetico: e o MESMO zero que custou dez tarefas a este projeto. A
    fusao da base real dava zero por ausencia de ENTRADA, e o zero foi lido como ausencia de caso.
    Um comando que reproduz esse zero por um `return` no lugar errado, e que nao reclama, leva quem
    rodar num banco novo a mesma conclusao falsa.

    Escolha entre as duas saidas do despacho: rodar a resolucao antes, e nao recusar a combinacao com
    codigo 2. Recusar obrigaria o operador a rodar dois comandos para a unica ordem que faz sentido,
    e nao existe segunda ordem valida: fundir antes de resolver nunca e o que alguem quer. Codigo de
    saida: o pior dos dois (`max`), porque uma etapa limpa nao apaga a reclamacao da outra.

    `--reparar` sozinho passou a sair 0 em vez de 2: ele FAZ trabalho, e imprimir "nada a fazer" e
    devolver uso errado depois de liberar ligacoes era falso. Codigo 2 fica para quando nada foi
    pedido.
    """
    sem_prova = backfill.identidade.ligacoes_sem_decisao_ativa(conn)
    merito = backfill.identidade.decisoes_sem_ligacao(conn)
    print(f"diagnostico da invariante: {len(sem_prova)} ligacao(oes) publicada(s) sem decisao ativa, "
          f"{len(merito)} decisao(oes) ativa(s) sem a ligacao")
    if args.diagnostico:
        for cid, pessoa in sem_prova[:50]:
            print(f"  sem prova   candidatura {cid}, ligada a pessoa {pessoa}")
        for cid, da_decisao, da_ligacao in merito[:50]:
            print(f"  merito      candidatura {cid}, decisao da pessoa {da_decisao}, "
                  f"ligacao em {da_ligacao}")
        return 1 if (sem_prova or merito) else 0
    if args.ano is None and not args.fusao and not args.reparar:
        print("nada a fazer: passe --ano para resolver identidade, --fusao para fundir, "
              "--reparar para liberar ligacao sem prova, ou --diagnostico")
        return 2
    codigo = 0
    if args.reparar:
        liberadas = backfill.reparar_identidade(conn)
        print(f"reparo: {liberadas} ligacao(oes) sem prova liberada(s). A proxima rodada religa as "
              f"que tiverem evidencia, COM evidencia.")
    if args.ano is not None:
        codigo = max(codigo, _resolver_identidade(conn, args))
    if args.fusao:
        codigo = max(codigo, _fundir(conn))
    return codigo


def comando_migrate(conn, args) -> int:
    from pathlib import Path
    sql_dir = Path(args.sql) if args.sql else Path(__file__).resolve().parent.parent.parent / "sql"
    aplicadas = db.migrate(conn, sql_dir)
    print(f"{len(aplicadas)} migracao(oes) aplicada(s) de {sql_dir}")
    for nome in aplicadas:
        print(f"  {nome}")
    return 0


def construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="portal", description="Portal de transparencia politica: coleta, carga e identidade")
    sub = parser.add_subparsers(dest="comando", metavar="{" + ",".join(COMANDOS) + "}")

    p = sub.add_parser("migrate", help="aplica as migracoes pendentes")
    p.add_argument("--sql", help="diretorio das migracoes (padrao: sql/ do repositorio)")
    p.set_defaults(funcao=comando_migrate)

    p = sub.add_parser("collect", help="coleta a base, ou os arquivos anuais da Camara de um ano")
    p.add_argument("--ano", type=int, action="append", default=[],
                   help="ano dos arquivos anuais da Camara (repetivel); sem ele, coleta a base")
    p.add_argument("--legislatura", type=int, action="append", default=[],
                   help="listagem de deputados de uma legislatura (repetivel); e o que a mensagem de "
                        "lacuna do `load` pede quando falta o mandato que cobre um ano")
    p.add_argument("--dependentes", action="store_true",
                   help="os recursos POR PARLAMENTAR, cujos nomes so existem depois do `load`: "
                        "mandatos, detalhe, filiacoes e comissoes de cada senador, e o historico de "
                        "cada deputado das legislaturas medidas. Sem o detalhe nenhum senador tem "
                        "data de nascimento, e sem data nenhum senador e aceito nem entra na fusao; "
                        "sem o historico nenhum deputado tem filiacao partidaria")
    p.add_argument("--senado-votacoes", nargs=2, metavar=("INICIO", "FIM"),
                   type=date.fromisoformat,
                   help="votacoes do Senado na janela AAAA-MM-DD AAAA-MM-DD (a fonte recusa janela "
                        "maior que 1 ano). Sem isto o portal nao tem NENHUMA votacao do Senado: a "
                        "carga tem passo para ela desde a Tarefa 9 e faltava a porta")
    p.add_argument("--senado-legislatura", type=int, action="append", default=[],
                   help="listagem de senadores de uma legislatura (repetivel): quem teve mandato "
                        "nela, em exercicio ou nao. E o que cadastra o ex-senador que votou, sem o "
                        "qual a votacao do Senado traz voto de quem nao tem pessoa no banco")
    p.add_argument("--refazer", action="store_true", help="ignora o estado e recoleta")
    p.set_defaults(funcao=comando_collect)

    p = sub.add_parser("load", help="transforma o bruto em nucleo (nenhuma rede)")
    p.add_argument("--continuar", action="store_true",
                   help="segue apos corpo recusado em vez de parar; ordem errada fica escondida")
    p.set_defaults(funcao=comando_load)

    p = sub.add_parser("backfill", help="coleta as eras do TSE, retomavel, e carrega")
    p.add_argument("--era", type=int, action="append", default=[],
                   help=f"era a coletar (repetivel); padrao: as {len(backfill.ERAS)} de ERAS")
    p.add_argument("--sem-base", action="store_true", help="nao coleta a etapa base antes das eras")
    p.add_argument("--sem-carga", action="store_true", help="coleta e nao carrega")
    p.add_argument("--continuar", action="store_true", help="na carga, segue apos corpo recusado")
    p.add_argument("--refazer", action="store_true", help="ignora o estado e recoleta")
    p.add_argument("--exigir-tudo-ok", action="store_true",
                   help="no fim, roda o portao do `freshness` e sai 1 se o portal nao sabe o que "
                        "devia saber (fonte caindo, recurso quebrado, lacuna acionavel). Sem isto a "
                        "rodada segue a regra do Ruling 112 e fonte fora do ar sai 0")
    p.set_defaults(funcao=comando_backfill)

    p = sub.add_parser("identity", help="resolve identidade, diagnostica/repara a invariante, funde")
    p.add_argument("--ano", type=int, help="ano do TSE contra o qual resolver")
    p.add_argument("--sistema", action="append", default=None, choices=["camara", "senado"],
                   help="sistema a resolver (repetivel); padrao: os dois")
    p.add_argument("--diagnostico", action="store_true", help="so lista as linhas inconsistentes")
    p.add_argument("--reparar", action="store_true",
                   help="libera a ligacao publicada sem decisao ativa (o ramo que tem reparo seguro)")
    p.add_argument("--fusao", action="store_true", help="funde as pessoas que o cpf_hash prova iguais")
    p.set_defaults(funcao=comando_identity)

    p = sub.add_parser("freshness", help="o que o portal sabe e o que ele NAO sabe, por fonte")
    p.add_argument("--exigir-tudo-ok", action="store_true",
                   help="sai com 1 se alguma fonte esta caindo ou nunca produziu copia valida")
    p.set_defaults(funcao=comando_freshness)
    return parser


def main(argv: list[str] | None = None, *, conexao: Callable[[], psycopg.Connection] | None = None) -> int:
    """Roda um comando e devolve o codigo de saida. Nunca levanta SystemExit.

    `conexao` existe para teste e para quem embute o cli: quando ele e dado, a conexao e DE QUEM
    CHAMOU, e este modulo nao a toca (a fixture da suite desfaz tudo por rollback, e um commit daqui
    quebraria o isolamento de nove arquivos de teste).

    AUTOCOMMIT na conexao que o cli abre, e e load-bearing, nao preferencia. Toda escrita do projeto
    ja esta enquadrada no proprio `with conn.transaction()` (os 17 carregadores, `registrar_coleta`,
    `resolver`, `aprovar`, `fusao.executar`, `_gravar_estado`), e com autocommit cada um desses
    blocos e um BEGIN/COMMIT de verdade. Sem autocommit, o PRIMEIRO `execute` solto abre uma
    transacao implicita que fica aberta, todo bloco seguinte vira savepoint dentro dela, e nada
    commita ate o fim: medido, um backfill interrompido perdia o `backfill_estado` das 15 eras e
    recomecava do zero, ou seja a retomada nao existia. A fixture `conn` da suite NAO expoe isso,
    porque ela desfaz tudo por rollback de proposito; quem mediu foi um teste com banco proprio
    (`test_o_estado_da_retomada_sobrevive_a_queda_do_processo`).
    """
    parser = construir_parser()
    args = parser.parse_args(argv)
    if args.comando is None:
        parser.print_help()
        return 2
    if getattr(args, "sistema", None) is None and args.comando == "identity":
        args.sistema = ["camara", "senado"]
    nossa = conexao is None
    conn = db.connect() if nossa else conexao()
    if nossa:
        conn.autocommit = True
    try:
        return args.funcao(conn, args)
    except (backfill.BancoInconsistente, LookupError, ValueError) as erro:
        # nao ha rollback a fazer: o que ja concluiu esta commitado, de proposito. A rodada que para
        # no meio deixa o que coletou e o estado de retomada no banco, que e o ponto do backfill.
        #
        # `ValueError` entra porque `resolver` levanta ValueError para ano sem o cargo do sistema, e
        # isso e USO ERRADO, nao defeito: `identity --ano 2024` nao tem como resolver a Camara, pois
        # ano municipal elege prefeito e vereador e nao tem nenhuma candidatura de DEPUTADO FEDERAL.
        # Sem este ramo o comando sai com traceback no lugar da frase que explica o que fazer.
        print(f"ERRO: {erro}", file=sys.stderr)
        return 1
    finally:
        if nossa:
            conn.close()


if __name__ == "__main__":   # pragma: no cover
    raise SystemExit(main())
