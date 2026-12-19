import assert from "node:assert/strict";
import { build } from "esbuild";
const result = await build({
  entryPoints: ["src/http.ts"],
  write: false,
  bundle: true,
  format: "esm",
});
const { ApiError, decode, transport } = await import(
  "data:text/javascript;base64," +
    Buffer.from(result.outputFiles[0].contents).toString("base64")
);
assert.deepEqual(await decode(Response.json({ total: 1 })), { total: 1 });
assert.equal(await decode(new Response(null, { status: 204 })), undefined);
for (const [status, body, message] of [
  [
    422,
    JSON.stringify({
      detail: [{ msg: "字段错误", input: "private" }, { msg: "长度超限" }],
    }),
    "字段错误，长度超限",
  ],
  [409, JSON.stringify({ detail: "简历版本冲突" }), "简历版本冲突"],
  [403, "<html>internal</html>", "当前账户无权执行此操作"],
  [502, "<html>internal</html>", "上游服务响应异常，请稍后重试"],
  [200, "<html>internal</html>", "服务返回的数据格式异常，请重试"],
]) {
  await assert.rejects(
    decode(new Response(body, { status })),
    (e) =>
      e instanceof ApiError && e.status === status && String(e) === message,
  );
}
const controller = new AbortController();
controller.abort();
await assert.rejects(
  transport("data:text/plain,ok", { signal: controller.signal }),
  { name: "AbortError" },
);
await assert.rejects(transport("invalid url"), {
  message: "网络连接失败，请检查服务后重试",
});
console.log("接口错误、校验信息、空响应、异常格式及取消请求测试通过");
