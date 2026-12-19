import { build } from "esbuild";
const result = await build({
  entryPoints: ["src/rank.ts"],
  write: false,
  bundle: true,
  format: "esm",
});
export const { rank } = await import(
  "data:text/javascript;base64," +
    Buffer.from(result.outputFiles[0].contents).toString("base64")
);
