import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";
import Rodape from "./rodape";

export const metadata: Metadata = {
  title: "Portal de transparência política",
  description: "Fatos de parlamentares brasileiros, cada um com link para o documento que o prova.",
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="pt-BR">
      <body>
        <header className="topo">
          <div className="topo-interno">
            <Link href="/">Portal de transparência política</Link>
            <span className="nota">cada fato leva ao documento que o prova</span>
          </div>
        </header>
        <main>{children}</main>
        {/* O rodape de frescor fica no layout: a data do que o leitor esta vendo nao e detalhe de
            uma pagina, e a pergunta "de quando e isto?" vale em todas elas. */}
        <Rodape />
      </body>
    </html>
  );
}
