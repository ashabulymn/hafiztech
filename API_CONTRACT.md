# HAFIZTECH — API Contract (Build 3)

Base URL: same origin. Auth: `Authorization: Bearer <token>` (from email-code
login or Google OAuth). All responses JSON. All tenant data is scoped to the
logged-in account; cross-account access returns 404. Descriptions in
Indonesian; menu/button/system text in English. Menus have NO numbers.

## Auth — `/api/auth`
- `GET /api/auth/config` → `{smtp_configured, oauth_configured, registration_contact, password_required: false}`
- `POST /api/auth/request-code` `{email}` → `{email, smtp_configured, sent, message, dev_code?}` (dev_code only when ALLOW_DEV_CODE=true)
- `POST /api/auth/verify-code` `{email, code}` → `{token, account:{id,email,is_owner,auto_accept}}` (403 + registration message if email not invited/listed)
- `GET /api/auth/me` → account
- `POST /api/auth/logout` → `{ok}`
- `POST /api/auth/auto-accept` `{auto_accept}` → `{auto_accept}`
- `GET /api/auth/oauth/google` → `{auth_url}` or 503 when unconfigured
- `GET /api/auth/oauth/google/callback?code=` → `{token, account}`

## Owner Space — `/api/owner` (owner only)
- `GET /api/owner/overview` → `{total_projects, active_agents, tasks_completed, scheduled_jobs, unread_messages, total_views, total_likes, total_posts, projects:[{id,name,status,automation_enabled,progress,missing,updated_at}], recent_posts}`
- `GET /api/owner/action-center` → `{items:[{id,title,why,project_id,risk,steps,deadline,verify_method,status,source}]}` (computed + stored)
- `POST /api/owner/action-center` `{title,why?,project_id?,risk?,steps?,deadline?,verify_method?}` → `{id,status}`
- `POST /api/owner/action-center/{id}/complete` → `{id,status: verified|needs_attention,message}` (auto-retest)
- `POST /api/owner/action-center/{id}/resolve` (computed items, id like `conn-3`) → `{id,verified,status}`
- `GET /api/owner/onboarding` → `{steps:[{step,label,hint,done,manual}],done,total}`
- `POST /api/owner/onboarding/{step}/done` → `{step,done,manual}`
- `GET /api/owner/global-toggle` → `{automation_global}`
- `POST /api/owner/global-toggle` `{enabled,confirm}` → `{requires_double_confirm:true,...}` when confirm=false, else `{automation_global}`
- `GET /api/owner/leader-limits` → `{limits,forbidden_default}`
- `POST /api/owner/leader-limits` `{limits:[...]}` → `{limits}`
- `GET /api/owner/users` → `{users:[{id,email,is_owner,created_at,last_login_at}],invites}`
- `POST /api/owner/users/invite` `{email}` → `{invited}`
- `POST /api/owner/users/{id}/message` `{body,link_url?,button_label?}` → `{id,to}`
- `GET /api/owner/users/{id}/login-history` → `{login_history}`
- `GET /api/owner/activity-log` → `{activity_log}`
- `GET /api/owner/login-log` → `{login_log}`
- `GET /api/owner/system-changes` → `{system_changes}` (root chatroom log)

## Connections — `/api/connections`
- `GET /api/connections/platforms` → `{platforms:[{key,label,connected,open_url}]}` (12 platforms: fb, ig, x, pinterest, thread, youtube, shopee, tiktok, github, email, gdrive, calendar). `connected` = HANYA yang statusnya `connected` terverifikasi (2 Des 2026).
- `GET /api/connections` → `{connections:[{id,platform,account_name,api_key_masked,auth_method,status,expires_at,days_left,health}]}` (token OAuth tidak pernah dikirim)
- `POST /api/connections` `{platform,account_name,api_key?,cookie?,auth_method:api|browser|cookie}` → connection, status awal SELALU `unverified`, `expires_at` NULL (2 Des 2026: tidak ada lagi `connected` + 90 hari karangan)
- `POST /api/connections/{id}/verify` → `{verified,detail,...connection}` — probe nyata (YouTube OAuth: channel; YouTube API key: video publik; YouTube Cookie: halaman utama, `isLoggedIn`; GitHub: /user). `connected` hanya bila probe berhasil; gagal auth → status `error`; tanpa probe → tetap `unverified` + penjelasan jujur
- `POST /api/connections/{id}/reauth` → verifikasi ulang nyata (YouTube OAuth: refresh token + cek channel). TIDAK PERNAH menandai `connected` tanpa bukti.
- `DELETE /api/connections/{id}?confirm=true` → `{deleted}` (confirm=false → `{requires_double_confirm:true}`; koneksi OAuth ikut dicabut tokennya di Google, best-effort)
- `GET /api/connections/{id}/open` → `{platform,account_name,open_url,browser:"internal"}`
- YouTube OAuth (2 Des 2026, client Google yang sama dengan login — `GOOGLE_CLIENT_ID/SECRET`):
  - `GET /api/connections/youtube/oauth/start` → `{auth_url}` (scope: openid email profile + youtube.readonly + youtube.upload; 503 bila OAuth belum dikonfigurasi)
  - `GET /api/connections/youtube/oauth/callback?code&state` → tukar code → token, ambil channel, simpan koneksi `connected`; redirect ke `/?youtube=connected` (gagal → `/?youtube=error&reason=...`)
  - `POST /api/connections/{id}/youtube/refresh` → `{refreshed,verified,channel,expires_at}` (refresh + cek channel)
  - `GET /api/connections/{id}/youtube/channel` → `{channel_id,title,subscribers,videos}`
  - **DIPARKIR 2 Des 19:08 WIB lalu DIKEMBALIKAN 2 Des 19:52 WIB (perintah akhi "plus oauth tolong tambahkan") sebagai metode ketiga, di samping API Key + Cookie.**
- YouTube API Key + Cookie (2 Des 2026):
  - `POST /api/connections` `{platform:"youtube", account_name, api_key, auth_method:"api"}` atau `{..., cookie, auth_method:"cookie"}` → status awal `unverified`; cookie ter-mask, tidak pernah dikirim utuh
  - Verify API key → `videos.list` video publik; verify Cookie → halaman utama YouTube (`isLoggedIn`)
  - `GET /api/connections/youtube/check-video?video=<id|url>` → `{found,title,channel_title,privacy_status,published_at,upload_status}` — API key: Data API (hanya Publik/Tidak publik; video Pribadi → `found:false` + catatan pakai Cookie); Cookie: Innertube player (bisa video Pribadi milik sendiri)

## Providers — `/api/providers`
- `GET /api/providers/types` → `{types:[{type,label,base_url,models:[{model,modality}]}]}` (openai, gemini, claude, deepseek)
- `GET /api/providers` → `{providers:[{id,type,name,base_url,api_key_masked,auth_type,models}]}` (muse2api = type openai + custom base_url)
- `POST /api/providers` `{type,name,base_url?,api_key?,auth_type?}` → provider (seeds default models)
- `PUT /api/providers/{id}` `{type,name,base_url?,api_key?,auth_type?}` → `{updated}`
- `DELETE /api/providers/{id}` → `{deleted}`
- `GET /api/providers/{id}/models` → `{models}`
- `POST /api/providers/{id}/models` `{model,modality}` → `{id,model,modality}`
- `POST /api/providers/{id}/test-model` `{model,modality}` → `{model,usable,reason,detail}` (not_configured when no key)
- `GET /api/providers/router/settings` → `{auto,chat_model_id,image_model_id,video_model_id}`
- `POST /api/providers/router/settings` `{auto,chat_model_id?,image_model_id?,video_model_id?}` → `{ok}`
- `GET /api/providers/router/pick?modality=chat|image|video` → `{modality,auto,model|null,notice}`
- `POST /api/providers/router/report-failure` `{modality,model,error}` → `{notified,message}`

## Bibles + Wrapper — `/api/bibles`, `/api/wrapper`
- `GET /api/bibles` → `{bibles:[{id,name,kind,description,version,rules,conflicts,projects}]}`
- `POST /api/bibles` `{name,kind:character|world,description?}` → `{id,name,kind}`
- `GET /api/bibles/{id}` → bible + `rules` + `timeline`
- `PUT /api/bibles/{id}` → `{updated}`
- `DELETE /api/bibles/{id}` → `{deleted}`
- `POST /api/bibles/{id}/rules` `{text,source?,must_contain?,must_not_contain?}` → `{rule_id,status:active|conflicted,conflict_with}`
- `POST /api/bibles/{id}/learn` — same as rules (auto-learn entry point)
- `POST /api/bibles/{id}/rules/{rule_id}/resolve` `{keep:new|old}` → `{resolved,keep}`
- `DELETE /api/bibles/{id}/rules/{rule_id}` → `{deleted}`
- `GET /api/bibles/{id}/timeline` → `{timeline}`
- `GET /api/bibles/{id}/versions` → `{versions}`
- `POST /api/bibles/{id}/versions` → `{bible_id,version}`
- `POST /api/bibles/{id}/assign` `{project_id}` → `{assigned}`
- `DELETE /api/bibles/{id}/assign/{project_id}` → `{unassigned}`
- `POST /api/bibles/{id}/duplicate` `{name,tweaks?}` → `{id,name,from_bible}`
- `POST /api/wrapper/build-prompt` `{project_id,task,prompt}` → `{project_id,prompt,rules_applied,memories_applied,sources}`
- `POST /api/wrapper/qc` `{project_id,draft,revision?}` → `{project_id,revision,passed,violations,auto_fix?}`

## Templates — `/api/templates`
- `GET /api/templates` → `{templates:[{id,name,category,description,structure,source}]}` (14 built-in)
- `GET /api/templates/{id}` → template
- `POST /api/templates/{id}/create-project` `{name,description?}` → project
- `POST /api/templates/learn-from-project` `{project_id,name,category,notes?}` → `{id,name,source:learned,checklist}` (400 if project not automation-ready)
- `DELETE /api/templates/{id}` (learned only) → `{deleted}`

## Skills & Tools — `/api/skills`, `/api/tools`
- `GET /api/skills` → `{skills:[{id,name,description,steps,source_url}]}`
- `POST /api/skills` `{name,description?,steps?}` → `{id,name}`
- `DELETE /api/skills/{id}` → `{deleted}`
- `GET /api/tools` → `{tools}`
- `POST /api/tools` `{name,kind?,detail?}` → `{id,name}`
- `DELETE /api/tools/{id}` → `{deleted}`
- `POST /api/skills/install` `{name,source_url,proceed?}` → `{status:awaiting_user_order|installed|cannot_install,risk_note,reachable?,problem?,message}` (never a system refusal)
- `GET /api/skills/installs` → `{installs}`

## Projects — `/api/projects`
- `GET /api/projects` → `{projects:[{id,name,description,template_id,niche,status,automation_enabled,timezone,checklist,checklist_done,checklist_total}]}`
- `POST /api/projects` `{name,description?,template_id?,niche?,timezone?}` → project (auto-creates leader + template agents/schedules + project chatroom with leader interview)
- `GET /api/projects/{id}` → project view
- `PUT /api/projects/{id}` `{name,description?,niche?,timezone?}` → project view
- `POST /api/projects/{id}/archive` → `{archived}` (automation off)
- `POST /api/projects/{id}/restore` → `{restored}`
- `GET /api/projects/{id}/checklist` → `{checklist:[{key,label,done}],done,total}` (keys: connection, template, bible, provider, leader, schedule)
- `POST /api/projects/{id}/automation` `{enabled}` → `{automation_enabled,warnings:[{missing,effect}],message}` (runs with warnings when checklist incomplete; 400 when global toggle OFF)
- `GET /api/projects/{id}/agents` → `{agents:[{id,name,role,jobdesk,status,last_worked_at}]}`
- `PUT /api/projects/{id}/agents/{agent_id}` `{jobdesk}` → `{updated}`
- `GET /api/projects/{id}/leader` → leader agent (+`working`)
- `POST /api/projects/{id}/leader/decide-agents` → `{agents_created}`
- `POST /api/projects/{id}/leader/check` → `{project_id,findings,proposals}`
- `POST /api/projects/{id}/leader/working` `{working,task?}` → `{working,task}`
- `POST /api/projects/{id}/leader/error` `{error}` → `{reported}`
- `POST /api/projects/{id}/leader/daily-summary` → `{summary}`
- `POST /api/projects/{id}/leader/propose` `{action,detail?}` → `{id,status:pending}`
- `GET /api/projects/{id}/leader/proposals` → `{proposals}`
- `POST /api/projects/{id}/leader/proposals/{id}/decide` `{approve}` → `{id,status}`
- `POST /api/projects/{id}/leader/execute` `{action,detail?}` → `{executed}` or `{needs_approval,approval_id}` for forbidden/limited actions
- `GET /api/projects/{id}/tasks` → `{tasks}`
- `POST /api/projects/{id}/tasks` `{title,kind?}` → `{id,title,status}`
- `PUT /api/projects/{id}/tasks/{id}` `{status:pending|running|done|failed|needs_owner}` → `{updated,status}`
- `POST /api/projects/{id}/tasks/{id}/revise` → `{task_id,revision,status}` (≥3 → needs_owner + urgent inbox)
- `GET /api/projects/{id}/schedules` → `{schedules:[{id,name,time,timezone,task,enabled,dry_run_done,retry_count,last_run_at,last_status,wib,wib_label}]}`
- `POST /api/projects/{id}/schedules` `{name,time:HH:MM,timezone?,task?}` → schedule + WIB
- `PUT /api/projects/{id}/schedules/{id}` → `{updated,...wib}`
- `DELETE /api/projects/{id}/schedules/{id}` → `{deleted}`
- `POST /api/projects/{id}/schedules/{id}/toggle` `{enabled}` → `{schedule_id,enabled}`
- `POST /api/projects/{id}/schedules/{id}/dry-run` → `{schedule_id,dry_run:true,posted:false,message}`
- `POST /api/projects/{id}/schedules/{id}/run` → `{schedule_id,status,posted,note}` (400 when automation OFF)
- `POST /api/projects/{id}/schedules/{id}/retry` → run result or `{status:max_retries}`
- `GET /api/projects/{id}/log?kind=` → `{log}`
- `GET /api/projects/{id}/memory` → `{memory}`
- `POST /api/projects/{id}/memory` `{content,kind?}` → `{id}`
- `GET /api/projects/{id}/export` → full project JSON (project, agents, tasks, schedules, memory, bibles, log)
- `POST /api/projects/{id}/backup` `{kind?}` → `{backup_id,kind}`
- `GET /api/projects/{id}/backups` → `{backups:[{id,at,kind}]}`
- `POST /api/projects/{id}/snapshots` `{label?}` → `{snapshot_id,label}`
- `GET /api/projects/{id}/snapshots` → `{snapshots:[{id,at,label}]}`
- `POST /api/projects/{id}/snapshots/{id}/rollback` → `{rolled_back_to,label}`
- `GET /api/projects/{id}/gallery` → `{gallery,storage}` (storage = Google Drive note)
- `POST /api/projects/{id}/gallery` `{title,kind?,drive_file_id?,drive_url?}` → `{id,title}`
- `GET /api/projects/{id}/stats` → `{totals:{views,likes,followers,posts},daily}`
- `POST /api/projects/{id}/stats` `{date,views?,likes?,followers?,posts?}` → `{ok}`
- `GET /api/projects/{id}/calendar` → `{calendar}`
- `POST /api/projects/{id}/calendar` `{date,title,kind?,status?}` → `{id}`
- `DELETE /api/projects/{id}/calendar/{id}` → `{deleted}`
- `GET /api/projects/{id}/ab-tests` → `{ab_tests}`
- `POST /api/projects/{id}/ab-tests` `{name,variant_a,variant_b}` → `{id,name}`
- `POST /api/projects/{id}/ab-tests/{id}/metric` `{variant:a|b,value}` → `{recorded}`
- `POST /api/projects/{id}/ab-tests/{id}/decide` → `{ab_test,winner,metric_a,metric_b}`
- `GET /api/projects/{id}/holidays` → `{holidays}`
- `POST /api/projects/{id}/holidays` `{date,name}` → `{id,date,name}`
- `DELETE /api/projects/{id}/holidays/{id}` → `{deleted}`

## Prompts / Chatrooms / Inbox / Search — `/api`
- `GET /api/chatrooms?include_archived=` → `{chatrooms:[{id,name,kind,project_id,pinned,archived}]}`
- `POST /api/chatrooms` `{name,kind:general|project|root,project_id?}` → `{id,name,kind}` (root = owner only, one only)
- `GET /api/chatrooms/{id}` → chatroom + `messages`
- `POST /api/chatrooms/{id}/pin` `{pinned}` → `{pinned}`
- `POST /api/chatrooms/{id}/archive` `{archived}` → `{archived}`
- `POST /api/chatrooms/{id}/messages` `{body}` → `{reply,auto_accept?,approval?,project_id?,risk_note?,reachable?}` — understands: keyword "semua accept dan otomatis"; "buatkan project <nama>"; "buatkan bible baru, salin <nama>..."; install links; risky words → approval request; project chatrooms store answers as project memory; root: `/change <teks>` logs a system change
- `GET /api/approvals?status=pending` → `{approvals}`
- `POST /api/approvals/{id}/decide` `{approve}` → `{id,status}`
- `GET /api/inbox` → `{messages,unread_count,unread_by_project}` (Menu Pesan)
- `POST /api/inbox/{id}/read` → `{read}`
- `GET /api/inbox/owner-messages` → `{messages,pending_popup}` (owner→user messages; popup until ack)
- `POST /api/inbox/owner-messages/{id}/ack` → `{acked}` ("sudah")
- `GET /api/search?q=` → `{query,results:[{id,name,type}]}` (project/bible/chatroom/log)
- `GET /api/browser/fetch?url=` → `{url,status,title,snippet}` (SSRF-guarded; 400 for private/local hosts)

## Misc
- `GET /health` → `{status:ok,app,version,smtp_configured,oauth_configured}`
- `GET /` → SPA index.html (or JSON when static is absent)
