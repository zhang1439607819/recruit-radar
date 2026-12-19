<script setup lang="ts">


import { computed, ref, onMounted, onUnmounted, watch } from "vue";
import {
  FileUp,
  ShieldCheck,
  Sparkles,
  GraduationCap,
  Compass,
  BriefcaseBusiness,
  Trash2,
  Save,
  Check,
} from "lucide-vue-next";
import { request } from "./api";
import { categories } from "./model";
import { profileKey as key } from "./rank";
import {account} from "./session";
import AccountSecurity from "./AccountSecurity.vue";
const names = {
  school: "院校",
  degree: "最高学历",
  major: "专业",
  graduation: "毕业年份",
  roles: "意向岗位",
  cities: "意向城市",
  skills: "技术技能",
  projects: "项目经历",
  experience: "实习与工作经历",
};
type Key = keyof typeof names;
type Fields = Record<Key, string>;
const keys = Object.keys(names) as Key[];
const empty = () => ({
  ...(Object.fromEntries(keys.map((k) => [k, ""])) as Fields),
  industries: [] as string[],
  channel: "校园招聘",
});
const form = ref(empty()),
  note = ref(""),
  busy = ref(""),
  error = ref(""),
  model = ref(""),
  time = ref(""),
  saved = ref(JSON.stringify(form.value));
const text = ref(""),
  checked = ref(""),
  picker = ref<HTMLInputElement>(),
  mode = ref(""),
  candidate = ref<Partial<Fields>>({}),
  selected = ref<Key[]>([]);
const dirty = computed(() => JSON.stringify(form.value) !== saved.value);
function pending() {
  return dirty.value || !!text.value.trim() || !!busy.value;
}
function allowLeave() {
  return (
    !pending() || confirm("离开将丢弃未保存的画像修改和简历正文。确认离开？")
  );
}
defineExpose({ allowLeave });
function warn(e: BeforeUnloadEvent) {
  if (pending()) {
    e.preventDefault();
    e.returnValue = true;
  }
}
onMounted(() => window.addEventListener("beforeunload", warn));
onUnmounted(() => window.removeEventListener("beforeunload", warn));
const found = computed(() => keys.filter((k) => candidate.value[k]));
const tags = computed(() => [
  ...new Set(
    form.value.skills
      .split(/[,，、；;\n]/)
      .map((s) => s.trim())
      .filter(Boolean),
  ),
]);
const fields = computed(() => keys.filter((k) => form.value[k].trim()).length);
const education: Key[] = ["school", "degree", "major", "graduation"];
const goals: Key[] = ["roles", "cities"];
const history: Key[] = ["projects", "experience"];
const emit = defineEmits<{ toast: [s: string] }>();
onMounted(async () => {
  try {
    const data = JSON.parse(localStorage.getItem(key) || "null");
    if (data) {
      form.value = { ...empty(), ...data.fields };
      saved.value = JSON.stringify(form.value);
      time.value = data.time;
    }
  } catch {
    error.value = "读取本机画像失败，请检查浏览器存储权限";
  }
  try {
    model.value = (await request<{model:string}>("/api/profile/config")).model;
  } catch {
    error.value = "模型配置读取失败，仍可手动填写";
  }
});
watch(text, () => {
  if (text.value !== checked.value) {
    candidate.value = {};
    selected.value = [];
    checked.value = "";
    note.value = "";
  }
});
async function run(label: string, fn: () => Promise<void>) {
  if (busy.value) return;
  busy.value = label;
  error.value = "";
  try {
    await fn();
  } catch (e) {
    error.value = String(e);
  } finally {
    busy.value = "";
  }
}
async function upload(e: Event) {
  const input = e.target as HTMLInputElement,
    file = input.files?.[0];
  input.value = "";
  if (!file || busy.value) return;
  if (file.size > 4000000) {
    error.value = "文件超过 4 MB";
    return;
  }
  if (text.value && !confirm("用文件内容替换当前简历正文？")) return;
  await run("读取简历", async () => {
    const ext = encodeURIComponent(file.name.split(".").pop() || "");
    const data = await request<{text:string;note?:string}>("/api/profile/import?ext=" + ext, {
      method: "POST",
      body: file,
      headers: { "Content-Type": "application/octet-stream" },
    });
    text.value = data.text;
    await preview();
    note.value = data.note || "";
  });
}
function show(data: { fields: Record<Key, string[]> }, label: string) {
  candidate.value = Object.fromEntries(
    keys.map((k) => [
      k,
      data.fields[k]?.join(history.includes(k) ? "\n" : "、") || "",
    ]),
  );
  selected.value = found.value.filter((k) => !form.value[k]);
  mode.value = label;
  if (!found.value.length)
    error.value = "未识别出可用字段，可补充正文或手动填写";
}
async function preview() {
  const data = await request<{fields:Record<Key,string[]>;text:string}>("/api/profile/preview", {
    method: "POST",
    body: JSON.stringify({ text: text.value }),
  });
  checked.value = data.text;
  text.value = data.text;
  show(data, "本地提取");
}
function ai() {
  if (
    !confirm(
      "将当前文本框全部内容发送给 " +
        model.value +
        "，可能产生费用。已核对并移除不希望分享的信息？",
    )
  )
    return;
  run("AI 解析", async () => {
    const data = await request<{fields:Record<Key,string[]>;tokens?:number}>("/api/profile/extract", {
      method: "POST",
      body: JSON.stringify({ text: text.value, consent: true }),
    });
    show(
      data,
      model.value + (data.tokens ? " · " + data.tokens + " tokens" : ""),
    );
  });
}
function clear() {
  text.value = "";
  checked.value = "";
  candidate.value = {};
  selected.value = [];
  error.value = "";
  note.value = "";
}
function apply() {
  for (const k of selected.value) form.value[k] = candidate.value[k] || "";
  clear();
  emit("toast", "已填入草稿，请核对后保存");
}
function save() {
  if (
    text.value.trim() &&
    !confirm("只保存画像表单，未填入的简历内容将被清空。确认保存？")
  )
    return;
  try {
    const stamp = new Date().toISOString();
    localStorage.setItem(
      key,
      JSON.stringify({ fields: form.value, time: stamp }),
    );
    time.value = stamp;
    saved.value = JSON.stringify(form.value);
    clear();
    emit("toast", "已保存到当前浏览器");
  } catch {
    error.value = "保存失败，请检查浏览器存储权限";
  }
}
function remove() {
  if (!confirm("清除当前浏览器中的画像、求职偏好和未保存的简历草稿？")) return;
  try {
    localStorage.removeItem(key);
    form.value = empty();
    saved.value = JSON.stringify(form.value);
    time.value = "";
    clear();
    emit("toast", "本机画像已清除");
  } catch {
    error.value = "清除失败，请检查浏览器存储权限";
  }
}
</script>
<template>
  <div class="profile">
    <AccountSecurity v-if="account" :allow-leave="allowLeave"/>
    <div class="columns">
      <div>
        <section class="settings">
          <h2><FileUp />导入简历</h2>
          <p>选择 PDF、Word 或 TXT（最多 4 MB），也可以直接粘贴简历。</p>
          <button class="upload" :disabled="!!busy" @click="picker?.click()">
            <FileUp />选择简历文件
          </button>
          <input
            hidden
            ref="picker"
            type="file"
            accept=".pdf,.doc,.docx,.txt"
            @change="upload"
          />
          <label
            >简历正文<textarea
              v-model="text"
              :disabled="!!busy"
              rows="7"
              maxlength="24000"
              placeholder="院校：示例大学&#10;专业：计算机科学与技术&#10;毕业年份：2027&#10;专业技能：Python、SQL"
            />
          </label>
          <small
            ><ShieldCheck />
            当前项目后端处理正文，不保存原文件。规则只遮盖部分常见联系方式。发送给模型前，请在上方手动核对姓名、住址等隐私。</small
          >
          <div class="buttons">
            <button
              :disabled="!!busy || text.trim().length < 2"
              @click="run('本地提取', preview)"
            >
              本地提取与脱敏
            </button>
            <button
              :disabled="!!busy || !model || !checked || checked !== text"
              @click="ai"
            >
              <Sparkles />AI 解析
            </button>
            <button v-if="text" :disabled="!!busy" @click="clear">
              清空正文
            </button>
          </div>
          <small>{{
            busy
              ? busy + "中…"
              : model
                ? "先本地提取，再确认是否发送给 " + model
                : "未配置模型，可使用本地提取。"
          }}</small>
          <p v-if="error || note" class="hot" role="alert">
            {{ error || note }}
          </p>
          <template v-if="found.length">
            <b>{{ mode }} · {{ found.length }} 项待核对</b>
            <small>默认只选空白项。勾选已有字段会覆盖对应草稿。</small>
            <label v-for="k in found" class="candidate"
              ><input type="checkbox" v-model="selected" :value="k" /><span
                ><b>{{ names[k] }}</b
                ><br />{{ candidate[k] }}</span
              ></label
            >
            <button
              class="primary"
              :disabled="!!busy || !selected.length"
              @click="apply"
            >
              填入所选字段
            </button>
          </template>
        </section>
        <section class="settings">
          <h2>画像概览</h2>
          <small
            >已填写 {{ fields }} / {{ keys.length }} 项 ·
            {{
              dirty
                ? "有未保存修改"
                : time
                  ? "保存于 " + new Date(time).toLocaleString("zh-CN")
                  : "尚未保存"
            }}</small
          >
          <progress :value="fields" :max="keys.length" />
          <b>{{
            [form.school, form.major, form.degree]
              .filter(Boolean)
              .join(" · ") || "待补充教育信息"
          }}</b>
          <p>{{ form.roles || "待填写意向岗位" }}　{{ form.cities }}</p>
          <div class="buttons">
            <span class="pill" v-for="s in tags">{{ s }}</span>
          </div>
        </section>
      </div>
      <form @submit.prevent="save">
        <section class="settings">
          <h2><GraduationCap />教育背景</h2>
          <div class="pairs">
            <label v-for="k in education"
              >{{ names[k]
              }}<input
                v-model="form[k]"
                :placeholder="
                  k === 'graduation' ? '例如 2027' : '请输入' + names[k]
                "
                :pattern="k === 'graduation' ? '[12][0-9]{3}' : undefined"
            /></label>
          </div>
        </section>
        <section class="settings">
          <h2><Compass />求职偏好</h2>
          <div class="pairs">
            <label v-for="k in goals"
              >{{ names[k]
              }}<input v-model="form[k]" placeholder="多个选项用顿号分隔"
            /></label>
          </div>
          <label
            >招聘类型<select v-model="form.channel">
              <option v-for="c in ['校园招聘', '社会招聘', '实习', '不限']">
                {{ c }}
              </option>
            </select></label
          >
          <div class="buttons">
            <button
              v-for="c in categories"
              type="button"
              :aria-pressed="form.industries.includes(c)"
              :class="{ active: form.industries.includes(c) }"
              @click="
                form.industries = form.industries.includes(c)
                  ? form.industries.filter((x) => x !== c)
                  : [...form.industries, c]
              "
            >
              <Check v-if="form.industries.includes(c)" />{{ c }}
            </button>
          </div>
          <small
            >可多选岗位类别，留空表示不限。偏好仅用于个人画像，不会修改采集规则。</small
          >
        </section>
        <section class="settings">
          <h2><BriefcaseBusiness />技能与经历</h2>
          <label
            >技术技能<textarea
              v-model="form.skills"
              placeholder="用顿号分隔，例如 Python、FastAPI、Redis"
            />
          </label>
          <label v-for="k in history"
            >{{ names[k]
            }}<textarea
              v-model="form[k]"
              rows="4"
              placeholder="记录你的职责、使用的技术与实际成果"
            />
          </label>
          <small
            >仅保存这些画像字段和偏好到当前浏览器。共享设备上其他使用者也可能查看，请及时清除。</small
          >
          <div class="buttons">
            <button class="primary" :disabled="!!busy"><Save />保存画像</button
            ><button type="button" :disabled="!!busy" @click="remove">
              <Trash2 />清除画像
            </button>
          </div>
        </section>
      </form>
    </div>
  </div>
</template>
<style scoped>
.columns {
  display: grid;
  grid-template-columns: minmax(0, 2fr) minmax(0, 3fr);
  gap: 20px;
}
form {
  display: block;
  padding: 0;
}
form,
.columns > div {
  min-width: 0;
}
.settings {
  grid-template-columns: minmax(0, 1fr);
  overflow-wrap: anywhere;
}
h2,
.buttons,
.candidate {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
h2 svg,
small svg {
  color: var(--blue);
  vertical-align: middle;
}
.pairs {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}
.upload {
  background: #f5f7ff;
  border: 1px dashed #93a4fa;
  color: #364bc8;
  padding: 20px;
}
.pill {
  background: #eef1ff;
  color: #384fc5;
  border-radius: 8px;
  padding: 4px 10px;
}
progress {
  width: 100%;
  accent-color: var(--blue);
}
.candidate {
  align-items: start;
  flex-wrap: nowrap;
  padding: 9px;
  background: #f6f8fc;
  border-radius: 9px;
  white-space: pre-wrap;
}
.candidate input {
  flex: none;
  width: 17px;
  height: 17px;
}
.candidate span {
  max-height: 145px;
  overflow: auto;
}
@media (max-width: 850px) {
  .columns {
    grid-template-columns: minmax(0, 1fr);
    gap: 0;
  }
}
@media (max-width: 530px) {
  .pairs {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
