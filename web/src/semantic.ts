// Explicit concept embeddings: each coordinate represents a recruitment domain.
// Keep ambiguous generic words (开发、管理、工程师、银行) out of the index.
const concepts = [
  "后端开发 服务端 后端 后台开发 微服务 分布式系统 接口开发 springboot spring django fastapi golang java",
  "前端开发 前端 网页开发 页面开发 浏览器端 web开发 vue react javascript typescript",
  "移动开发 移动端 客户端开发 安卓 android ios flutter swift",
  "软件测试 测试开发 自动化测试 质量保障 质量保证 功能测试 性能测试 selenium",
  "基础设施运维 系统运维 云计算 容器平台 云原生 平台运维 生产运维 站点可靠性 kubernetes docker devops sre",
  "网络安全 信息安全 网络与信息安全 安全运营 网络防护 等级保护 数据安全",
  "人工智能 机器学习 深度学习 算法工程 神经网络 人工智能 pytorch tensorflow",
  "语言模型 大模型 语言模型 自然语言处理 智能问答 检索增强 知识库问答 智能体 ai应用 nlp llm rag",
  "数据分析 经营分析 商业分析 商业智能 用户分析 数据可视化 数据挖掘 报表分析 tableau powerbi",
  "数据工程 大数据 数据仓库 数仓 数据治理 数据开发 数据平台 数据集成 数据管道 etl spark hadoop flink",
  "数据库管理 数据库运维 数据库管理 数据库管理员 dba",
  "产品管理 产品经理 产品策划 产品设计 需求分析 需求管理 产品规划",
  "风险管理 风控 风险控制 风险管理 信用风险 风险计量 风险建模 授信审批 信贷审核",
  "反洗钱 反洗钱 可疑交易 大额交易监测 客户尽职调查 aml",
  "审计 内部审计 稽核 审计 内控检查",
  "会计核算 财务会计 财务核算 会计 总账 财务报表 账务处理 财务管理",
  "投资研究 投研 证券研究 行业研究 权益研究 投资分析",
  "银行业务 柜员 柜面服务 柜面业务 综合柜台 营业网点 大堂经理 银行柜台",
  "客户营销 客户经理 业务拓展 客户拓展 市场营销 销售代表 渠道销售",
  "管理培训 管培生 管理培训生 储备干部 轮岗培养",
  "人力资源 人事管理 人力资源 薪酬绩效 招聘专员 员工关系 组织发展 hrbp",
  "党建 党建 党务 党群工作 组织宣传",
  "法律合规 法务 法律事务 合规管理 法律审核 合同审查",
  "电力系统 电气工程 电网调度 变电运行 输配电 电力系统 继电保护",
  "机械设计 机械工程 机械设计 结构设计 机械制造 机电一体化",
  "电子硬件 嵌入式 单片机 硬件开发 电路设计 芯片设计 集成电路 fpga 驱动开发",
  "教学 教师 教学 教研 授课 讲师",
  "语言翻译 翻译 译审 英文译审 口译 笔译 同声传译 外事翻译 本地化翻译",
  "临床医疗 临床医生 内科医师 外科医师 住院医师 主治医师 全科医生 临床医学",
  "生物医药 生物信息 基因测序 药学研发 药物分析 分子生物学 临床试验",
  "新能源双碳 新能源 光伏 风电 储能 碳中和 碳达峰 氢能",
  "通信网络 通信工程 无线通信 5g 光通信 核心网 智算网络",
  "烟草专卖 烟草 中烟 卷烟工艺 烟叶评级 专卖稽查",
].map((line) => {
  const [name, ...terms] = line.split(" ");
  return {
    name,
    patterns: [...new Set([name, ...terms])].map(
      (term) =>
        new RegExp(
          /^[a-z]/i.test(term)
            ? "(?:^|[^a-z0-9])" + term + "(?![a-z0-9])"
            : term,
          "i",
        ),
    ),
  };
});
function embed(text: string) {
  const input = text.replace(/spring\s+boot/gi, "springboot");
  const vector = concepts.map(({ patterns }) =>
    Math.sqrt(patterns.filter((re) => re.test(input)).length),
  );
  const norm = Math.hypot(...vector) || 1;
  return vector.map((x) => x / norm);
}
export type Feedback = {
  id: number;
  title: string;
  user_status: "saved" | "applied" | "ignored";
};
const weights = { saved: 2, applied: 3, ignored: -2 };
export function retrieval(roles: string, skills: string, history: Feedback[]) {
  const primary = embed(roles),
    secondary = embed(skills);
  const query = primary.map((v, i) =>
    Math.max(v, secondary[i] * (primary.some(Boolean) ? 0.45 : 1)),
  );
  const norm = Math.hypot(...query) || 1;
  // A posting must never reinforce itself when bookmarked.
  const totals = concepts.map(() => 0),
    own = new Map<number, number[]>();
  for (const j of history) {
    const v = embed(j.title).map((x) => x * weights[j.user_status]);
    own.set(j.id, v);
    v.forEach((x, i) => (totals[i] += x));
  }
  return (id: number, text: string) => {
    const v = embed(text);
    let similarity = 0,
      affinity = 0,
      best = 0,
      label = "",
      signal = 0,
      topic = "";
    v.forEach((x, i) => {
      const part = (x * query[i]) / norm;
      similarity += part;
      if (part > best) {
        best = part;
        label = concepts[i].name;
      }
      const delta = x * (totals[i] - (own.get(id)?.[i] || 0));
      affinity += delta;
      if (Math.abs(delta) > Math.abs(signal)) {
        signal = delta;
        topic = concepts[i].name;
      }
    });
    const adjustment = Math.round(5 * Math.tanh(affinity / 4));
    return {
      similarity,
      label,
      adjustment,
      topic: signal * adjustment > 0 ? topic : "综合方向",
    };
  };
}
