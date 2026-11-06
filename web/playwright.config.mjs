// Config em JS, e nao em TS, de proposito: o harness (preparar.mjs, global-setup.mjs) roda tambem
// fora do Playwright, com `node` puro, para olhar a tela com a fixture sem subir o gate inteiro.
import { defineConfig, devices } from "@playwright/test";
import { dsnDoTeste } from "./tests/fixture/preparar.mjs";

const PORTA = Number(process.env.PORTAL_WEB_PORT ?? 3100);

export default defineConfig({
  testDir: "./tests",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  reporter: [["list"]],
  // O banco do gate e criado e semeado aqui. ELE RODA DEPOIS DO `webServer`, nao antes: a ordem
  // esta medida e explicada em `tests/global-setup.mjs`, e e por isso que a url de prontidao
  // abaixo nao consulta o banco.
  globalSetup: "./tests/global-setup.mjs",
  use: {
    baseURL: `http://127.0.0.1:${PORTA}`,
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    // `next build` e `next start`, e nao `next dev`: o gate tem de medir o que o leitor recebe, e o
    // dev server serve outra coisa (compila sob demanda, nao aplica a mesma renderizacao).
    command: "npm run build && npm run start",
    // Prontidao do PROCESSO. A do banco e esperada pelo globalSetup, em /pronto/banco.
    url: `http://127.0.0.1:${PORTA}/pronto`,
    reuseExistingServer: false,
    timeout: 180_000,
    stdout: "pipe",
    stderr: "pipe",
    env: {
      PORTAL_PG_DSN: dsnDoTeste(),
      PORT: String(PORTA),     // `next start` le PORT; o -p ficaria preso no package.json
    },
  },
});
