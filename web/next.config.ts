import type { NextConfig } from "next";

const config: NextConfig = {
  // `pg` abre socket e le arquivo de certificado: o bundler do servidor tem de deixar o modulo
  // nativo em paz, senao o build quebra em tempo de execucao e nao em tempo de build.
  serverExternalPackages: ["pg"],
  reactStrictMode: true,
};

export default config;
