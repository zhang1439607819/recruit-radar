// Synthetic retrieval regression set (V1.6: adds NDCG@3 alongside Recall@3 & MRR@3).
// For multi-source graded-relevance held-out evaluation, run:
//   cd backend && ../.venv/bin/python -m app.pipeline.eval_benchmark
import { rank } from "./load-rank.mjs";
const cases = [
  ["反洗钱", "可疑交易监测岗", "反洗钱专员"],
  ["数据工程", "数仓开发岗", "数据工程师"],
  ["后端开发", "微服务研发", "服务端开发工程师"],
  ["前端开发", "前端开发工程师", "网页开发岗"],
  ["信息安全", "网络防护岗", "网络安全工程师"],
  ["银行柜员", "综合柜台岗", "银行柜员"],
  ["人工智能", "机器学习研究员", "人工智能算法岗"],
  ["法律事务", "合同审查岗", "法律事务专员"],
  ["软件测试", "质量保障岗", "软件测试工程师"],
  ["翻译", "英文译审", "翻译岗"],
  ["财务会计", "财务会计岗", "总账专员"],
  ["临床医生", "内科医师", "临床医生"],
];
const titles = [
  "项目管理岗",
  "银行客户经理",
  "数据录入岗",
  "信息系统管理岗",
  "算法产品经理",
  "安全生产岗",
  "证券研究员",
  "柜面系统开发岗",
  ...cases.flatMap((c) => c.slice(1)),
];
const items = titles.map((title, id) => ({
  id,
  title,
  location: "全国",
  tags: [],
  warnings: [],
  requirements: {},
}));
function ndcgAt3(hits, relevantCount) {
  const dcg = hits.reduce(
    (s, hit, i) => s + (hit ? 1 / Math.log2(i + 2) : 0),
    0,
  );
  const ideal = Array.from({ length: Math.min(3, relevantCount) }, (_, i) =>
    1 / Math.log2(i + 2),
  ).reduce((a, b) => a + b, 0);
  return ideal ? dcg / ideal : 0;
}
console.log(
  cases.length +
    " 组意向 / " +
    items.length +
    " 个岗位，关闭历史偏好，应用默认方向筛选",
);
const table = cases.map(([roles, ...relevant]) => {
  const person = {
    roles,
    skills: "",
    degree: "",
    major: "",
    cities: "",
    industries: [],
    graduation: "",
    channel: "",
  };
  function metrics(feedback) {
    const visible = rank(items, person, feedback).filter(
      (j) =>
        !j.match.blocked.length && !j.match.checks.includes("缺少岗位方向依据"),
    );
    const hits = visible.slice(0, 3).map((j) => relevant.includes(j.title));
    const first = hits.indexOf(true);
    return [
      hits.filter(Boolean).length / relevant.length,
      first < 0 ? 0 : 1 / (first + 1),
      ndcgAt3(hits, relevant.length),
    ];
  }
  return [roles, ...metrics(undefined), ...metrics([])];
});
console.table(
  table.map(
    ([意向, 基础召回, 基础MRR, 基础NDCG, 混排召回, 混排MRR, 混排NDCG]) => ({
      意向,
      基础召回,
      混排召回,
      基础NDCG: Number(基础NDCG.toFixed(3)),
      混排NDCG: Number(混排NDCG.toFixed(3)),
    }),
  ),
);
// V2.5.4 synthetic set. Compare at the same three decimals shown in reports.
const baselines = [
  ["基础 Recall@3", 0.583],
  ["基础 MRR@3", 1],
  ["基础 NDCG@3", 0.671],
  ["混排 Recall@3", 1],
  ["混排 MRR@3", 1],
  ["混排 NDCG@3", 0.993],
];
for (const [i, [key, minimum]] of baselines.entries()) {
  const score = table.reduce((sum, row) => sum + row[i + 1], 0) / table.length;
  const displayed = score.toFixed(3);
  console.log(key, displayed);
  if (process.argv.includes("--check") &&
      (!Number.isFinite(score) || Number(displayed) < minimum)) {
    console.error(`${key} 低于回归基线，实测 ${displayed}，要求至少 ${minimum}`);
    process.exitCode = 1;
  }
}
