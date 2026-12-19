import {storageKey} from "./session";
import { retrieval, type Feedback } from "./semantic";
import type { Job } from "./model";
export const profileKey = storageKey("recruit.profile.v1");
export type Person = {
  degree: string;
  major: string;
  graduation: string;
  roles: string;
  skills: string;
  cities: string;
  industries: string[];
  channel: string;
};
export function getProfile(): Person | undefined {
  try {
    const p = JSON.parse(localStorage.getItem(profileKey) || "null")?.fields;
    if (
      !p ||
      ![p.major, p.roles, p.skills, p.cities, ...p.industries].some((x) =>
        x?.trim(),
      )
    )
      return;
    const {
      degree,
      major,
      graduation,
      roles,
      skills,
      cities,
      industries,
      channel,
    } = p;
    return {
      degree,
      major,
      graduation,
      roles,
      skills,
      cities,
      industries,
      channel,
    };
  } catch {
    return;
  }
}
export type Candidate = Job & {
  requirements: Record<string, string[]>;
  warnings: string[];
};
export type ChannelDetail = {
  semantic: { hit: boolean; rank: number | null; score: number; label: string };
  skill: { hit: boolean; rank: number | null; score: number; matched: string[] };
  city: { hit: boolean; rank: number | null; score: number; matched: string };
  quality: { hit: boolean; rank: number | null; score: number; completeness: number };
};
export type Match = {
  score: number;
  reasons: string[];
  checks: string[];
  gaps: string[];
  blocked: string[];
  channels?: ChannelDetail;
  rrf_score?: number;
  quality_score?: number;
  recall_hits?: string[];
  feedback_delta?: number;
};
const split = (s: string) =>
  Array.from(
    new Set(
      s
        .split(/[,，、;；\n]+/)
        .map((x) => x.trim())
        .filter(Boolean),
    ),
  );
const lower = (x: string) => x.toLowerCase().replace(/\s+/g, "");
const groups = [
  ["软件开发", "后端", "服务端", "后台开发", "软件工程师", "程序员"],
  [
    "人工智能",
    "ai应用",
    "大模型",
    "算法",
    "机器学习",
    "深度学习",
    "自然语言处理",
    "rag",
  ],
  ["前端", "网页开发"],
  ["数据分析", "数据科学", "大数据", "数据工程"],
  ["信息安全", "网络安全", "安全工程"],
  ["金融科技", "信息科技", "科技岗"],
  ["管理培训生", "管培生"],
];
function vectorize(input: string) {
  const words = lower(input).match(/[a-z0-9+#.]+|[一-龥]+/g) || [];
  const tokens = new Set<string>();
  for (const word of words) {
    if (/^[a-z0-9]/.test(word)) tokens.add(word);
    else
      for (let i = 0; i < word.length - 1; i++)
        tokens.add(word.slice(i, i + 2));
  }
  groups.forEach((g, i) => {
    if (g.some((x) => lower(input).includes(x))) tokens.add("@" + i);
  });
  return [...tokens];
}
// Binary term frequency and smoothed inverse document frequency, cosine normalized.
function similarities(query: string, docs: string[]) {
  const vectors = docs.map(vectorize),
    df = new Map<string, number>();
  for (const v of vectors) for (const t of v) df.set(t, (df.get(t) || 0) + 1);
  const q = new Set(vectorize(query));
  const weight = (t: string) =>
    ((t.startsWith("@") ? 2 : 1) *
      (1 + Math.log((1 + docs.length) / (1 + (df.get(t) || 0))))) **
    2;
  const norm = (v: string[]) => Math.sqrt(v.reduce((s, t) => s + weight(t), 0));
  const qnorm = norm([...q]);
  return vectors.map(
    (v) =>
      v.reduce((s, t) => s + (q.has(t) ? weight(t) : 0), 0) /
      (qnorm * norm(v) || 1),
  );
}
function degree(value: string) {
  return ["专科", "本科", "硕士", "博士"].findIndex((x) =>
    value.replace("大专", "专科").includes(x),
  );
}
function skillIn(term: string, text: string) {
  const escaped = term.replace(/[.*+?^$\x7b\x7d()|[\]\\]/g, "\\$&");
  return new RegExp("(?:^|[^a-z0-9])" + escaped + "(?![a-z0-9])", "i").test(
    text,
  );
}
export function rank(items: Candidate[], p: Person, feedback?: Feedback[]) {
  const retrieve = feedback
    ? retrieval(p.roles, p.skills, feedback)
    : undefined;
  const roles = split(p.roles),
    cities = split(p.cities),
    skills = split(p.skills);
  const docs = items.map((j) =>
    [
      j.title,
      ...(j.requirements.岗位职责 || []),
      ...(j.requirements.技能 || []),
    ].join(" "),
  );
  const sim = similarities([p.roles, p.skills, p.major].join(" "), docs);
  return items
    .map((j, i) => {
      const r = j.requirements,
        reasons: string[] = [],
        checks: string[] = [...j.warnings],
        blocked: string[] = [],
        gaps: string[] = [];
      let score = 0;
      function add(n: number, why: string) {
        if (n > 0) {
          score += n;
          reasons.push(why + " +" + n);
        }
      }
      const title = lower(j.title);
      const exact = roles.find(
        (role) =>
          title.includes(lower(role)) ||
          (title.length >= 4 && lower(role).includes(title)),
      );
      const related = groups.find(
        (g) =>
          g.some((k) => lower(p.roles).includes(k)) &&
          g.some((k) => title.includes(k)),
      );
      if (exact) add(25, "岗位方向相符");
      else if (related)
        add(14, "相关方向：" + related.find((k) => title.includes(k)));
      const result = retrieve?.(j.id, docs[i]);
      const semantic =
        result && result.similarity >= 0.32
          ? Math.round(15 * result.similarity)
          : 0;
      const lexical = Math.min(15, Math.round(sim[i] * 45));
      if (result && semantic > lexical)
        add(semantic, "语义相关：" + result.label);
      else add(lexical, "文本相似");
      const hits = skills.filter((k) => skillIn(k, docs[i]));
      if (hits.length)
        add(
          Math.min(15, hits.length * 5),
          "技能包含 " + hits.slice(0, 3).join("、"),
        );
      for (const s of split((r.技能 || []).join("、")))
        if (!skills.some((k) => skillIn(k, s))) gaps.push(s);
      const city = cities.find((c) =>
        j.location.includes(c.replace(/市$/, "")),
      );
      if (city) add(15, "地点包含 " + city);
      else if (cities.length)
        checks.push(
          j.location && j.location !== "全国"
            ? "工作地点与意向不同"
            : "具体工作城市待确认",
        );
      if (p.industries.includes(j.category)) add(5, "意向类别 " + j.category);
      const requirements =
        r.学历 ||
        j.tags.filter((x) =>
          /^(本科|硕士|博士|大专|专科)(研究生)?(及以上)?$/.test(x),
        );
      const d = degree(p.degree),
        min = degree(requirements[0] || "");
      if (
        d >= 0 &&
        min >= 0 &&
        requirements.length === 1 &&
        /^(本科|硕士|博士|大专|专科)(研究生)?(学历)?(及以上)?$/.test(
          requirements[0],
        )
      ) {
        if (d < min) blocked.push("学历要求 " + requirements[0]);
        else if (d === min || requirements[0].includes("以上"))
          add(5, "学历符合 " + requirements[0]);
        else checks.push("核对学历限制 " + requirements[0]);
      } else checks.push("学历条件待核实");
      const major = (r.专业 || []).join("、");
      if (p.major && major && !j.warnings.length) {
        if (major.includes(p.major)) add(10, "专业明确列出");
        else if (/^(不限专业|专业不限|不限)$/.test(major)) add(4, "专业不限");
        else if (
          /计算机|软件工程|人工智能/.test(p.major) &&
          /计算机|软件工程|人工智能/.test(major)
        ) {
          add(5, "专业方向相关");
          checks.push("核对专业代码");
        } else checks.push("核对专业限制：" + major.slice(0, 70));
      } else checks.push("专业条件待核实");
      const year = (r.毕业届别 || []).join("、") || j.title;
      const years = [...year.matchAll(/(20\d{2})\s*届/g)].map((m) => m[1]);
      if (p.graduation && years.includes(p.graduation)) add(5, "毕业届别相符");
      else if (p.graduation && /^仅限20\d{2}届(应届毕业生)?$/.test(year))
        blocked.push("届别限制 " + year);
      else if (p.graduation && p.channel === "校园招聘")
        checks.push(years.length ? "公告届别不同，请核对" : "毕业届别待确认");
      const hiring = [j.title, ...j.tags, ...(r.招聘类型 || [])].join(" ");
      const target: Record<string, RegExp> = {
        校园招聘: /校招|校园招聘|应届/,
        社会招聘: /社招|社会招聘/,
        实习: /实习/,
      };
      if (target[p.channel]?.test(hiring)) add(5, "招聘类型相符");
      else if (
        target[p.channel] &&
        /校招|校园招聘|社招|社会招聘|实习/.test(hiring)
      )
        checks.push("核对招聘类型");
      for (const k of ["政治面貌", "经验"])
        if (r[k]?.length) checks.push(k + "：" + r[k].join("、").slice(0, 80));
      if (!j.deadline) checks.push("报名截止时间待核实");
      if (!exact && !related && !hits.length && !semantic && sim[i] < 0.055)
        checks.push("缺少岗位方向依据");
      if (result?.adjustment) {
        const delta = Math.min(
          100 - score,
          Math.max(-score, result.adjustment),
        );
        if (delta) {
          score += delta;
          reasons.unshift(
            "行为偏好：" + result.topic + " " + (delta > 0 ? "+" : "") + delta,
          );
        }
      }
      return { ...j, match: { score, reasons, checks, gaps, blocked } };
    })
    .sort(
      (a, b) =>
        b.match.score - a.match.score ||
        a.match.checks.length - b.match.checks.length,
    );
}
