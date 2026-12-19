export const categories = [
  "央国企",
  "银行",
  "公务员",
  "事业编",
  "教资",
  "其他",
];
export const states = {
  new: "未处理",
  saved: "想投",
  applied: "已投递",
  ignored: "已忽略",
};
export const pipelineStages = [
  "",
  "网申已投",
  "笔试",
  "一面",
  "二面",
  "终面",
  "Offer",
  "已结束",
] as const;
export type Status = keyof typeof states;
export interface Job {
  version?:number;
  match?: import("./rank").Match;
  requirements?: Record<string, string[]>;
  id: number;
  title: string;
  company: string;
  location: string;
  category: string;
  source: string;
  url: string;
  deadline: string;
  publish_date: string;
  days_left: number | null;
  notes: string;
  tags: string[];
  user_status: Status;
  pipeline_stage?: string;
  next_event_at?: string;
  next_event_title?: string;
}
export interface UpcomingEvent {
  job_id: number;
  title: string;
  company: string;
  category: string;
  user_status: Status;
  pipeline_stage: string;
  next_event_at: string;
  next_event_title: string;
  days_until: number;
  urgent_48h: boolean;
  url: string;
}
export interface Stats {
  total_jobs: number;
  new_today: number;
  urgent_3d: number;
  soon_7d: number;
  saved_count: number;
  applied_count: number;
  interview_count?: number;
  upcoming_events_count?: number;
  expired_count?: number;
  healthy_sources?: number;
  total_sources?: number;
  by_category: Record<string, number>;
}
export const colors = [
  "#4964ee",
  "#15b59a",
  "#9668e9",
  "#f8a540",
  "#509fea",
  "#9baac0",
];
export function isStaleNoDeadline(j: Job) {
  if (j.deadline || !j.publish_date || j.publish_date.length < 10) return false;
  const pubMs = Date.parse(j.publish_date.slice(0, 10));
  if (Number.isNaN(pubMs)) return false;
  return (Date.now() - pubMs) / 86400_000 > 90;
}
export function due(j: Job) {
  const n = j.days_left;
  if (n == null) {
    return isStaleNoDeadline(j)
      ? "已超期（" + j.publish_date.slice(0, 10) + "发布）"
      : "截止待定";
  }
  return n < 0
    ? "已截止"
    : n === 0
      ? "今天截止"
      : n <= 7
        ? "剩 " + n + " 天"
        : j.deadline + " 截止";
}
