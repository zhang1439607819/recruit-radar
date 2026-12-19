import assert from "node:assert/strict";
import { rank } from "./load-rank.mjs";
const profile = {
  degree: "硕士",
  major: "计算机科学与技术",
  roles: "Python后端开发工程师",
  skills: "Java、Python、C++",
  cities: "上海",
  industries: ["银行"],
  channel: "校园招聘",
  graduation: "2027",
};
const job = {
  title: "前端开发工程师",
  requirements: { 技能: ["JavaScript"] },
  tags: [],
  location: "全国",
  warnings: [],
};
const [good, other] = rank(
  [
    job,
    {
      ...job,
      title: "Python后端开发工程师",
      location: "上海",
      category: "银行",
      tags: ["校招"],
      requirements: {
        学历: ["本科及以上"],
        毕业届别: ["2027届"],
        专业: [profile.major],
        技能: ["Java、Python、C++"],
      },
    },
  ],
  profile,
);
assert.equal(good.match.score, 100);
assert.deepEqual(other.match.gaps, ["JavaScript"]);
assert(!other.match.reasons.some((s) => /相关方向|技能包含/.test(s)));
assert(other.match.checks.includes("学历条件待核实"));
assert.deepEqual(other.match.blocked, []);
const [conflict] = rank(
  [{ ...job, requirements: { 学历: ["博士"], 毕业届别: ["仅限2026届"] } }],
  profile,
);
assert.equal(conflict.match.blocked.length, 2);
console.log("推荐排序、技能边界、缺失字段与明确限制检查通过");

const person = {
  ...profile,
  roles: "反洗钱",
  skills: "",
  major: "",
  cities: "",
  industries: [],
};
const sample = { ...job, id: 1, title: "可疑交易监测岗", requirements: {} };
const evaluate = (feedback) => rank([sample], person, feedback)[0].match;
const basic = evaluate(),
  semantic = evaluate([]);
assert(basic.checks.includes("缺少岗位方向依据"));
assert(!semantic.checks.includes("缺少岗位方向依据"));
assert(semantic.reasons.includes("语义相关：反洗钱 +15"));
const action = (user_status, id = 2) => ({
  id,
  title: "客户尽职调查",
  user_status,
});
assert.equal(evaluate([action("saved", 1)]).score, semantic.score);
assert(evaluate([action("applied")]).score > evaluate([action("saved")]).score);
assert(evaluate([action("ignored")]).score < semantic.score);
assert.equal(
  evaluate([action("ignored"), action("saved", 3)]).score,
  semantic.score,
);
assert.equal(
  evaluate(Array.from({ length: 50 }, (_, i) => action("applied", i + 2)))
    .score,
  semantic.score + 5,
);
assert.equal(
  rank([{ ...sample, requirements: { 学历: ["博士"] } }], person, [
    action("saved"),
  ])[0].match.blocked.length,
  1,
);
assert.deepEqual(
  rank([{ ...sample, title: "文物修复" }], person, []),
  rank([{ ...sample, title: "文物修复" }], person),
);
console.log("语义召回、行为偏好、分值上限、条件冲突与词表回退通过");
for (const [roles, title] of [
  ["投资研究", "机器学习研究员"],
  ["银行柜员", "柜面系统开发岗"],
  ["Java", "JavaScript"],
]) {
  const [item] = rank([{ ...sample, title }], { ...person, roles }, []);
  assert(!item.match.reasons.some((s) => s.includes("语义相关")));
}
for (const [roles, title] of [
  ["翻译", "英文译审"],
  ["临床医生", "内科医师"],
]) {
  const [item] = rank([{ ...sample, title }], { ...person, roles }, []);
  assert(item.match.reasons.some((s) => s.includes("语义相关")));
  assert(!item.match.checks.includes("缺少岗位方向依据"));
}
console.log("V1.6 扩展词表 OOV（翻译/临床医生）与反向边界检查通过");
