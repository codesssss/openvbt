/* Two local interface languages. User titles, notes and custom catalog names are
 * marked translate=no and are never passed through the interface dictionary. */
(() => {
 function detectSystemLanguage(){
  const list=Array.isArray(navigator.languages)&&navigator.languages.length?navigator.languages:[navigator.language||'zh-CN'];
  return list.some(l=>/^zh\b/i.test(String(l)))?'zh-CN':'en';
 }
 let savedLang=null;
 try{savedLang=JSON.parse(localStorage.getItem('openvbt-preferences')||'{}').language||null;}catch(_){}
 const language=savedLang||detectSystemLanguage();
 document.documentElement.lang=language;
 if(language!=='en'){
  window.OpenVBTI18n={language,text:v=>v,apply:()=>{}};
  return;
 }
 document.title='OpenVBT · Training analysis';
 const dictionary={'OpenVBT 首页':'OpenVBT home','主导航':'Main navigation',
 '怎样体验':'How to try it','检查橙框和实际片径。示例片径为 45 cm。':'Check the orange box and actual plate diameter. The sample uses 45 cm.',
 '确认后自动分析杠铃与骨架。':'Confirm to analyze the barbell and pose automatically.',
 '先看曲线和角度，再播放视频，按需开启轨迹或骨架。':'Review the charts and angles, then play the clip and choose your overlays.',
 '确认后自动分析杠铃和人体骨架。':'Confirm to analyze the barbell and pose automatically.',
 '正在分析训练视频':'Analyzing your video','确认杠铃片后，自动计算轨迹、速度和动作角度。':'After plate confirmation, the app calculates path, velocity and angles.',
 '正在定位训练者':'Locating the lifter','正在分析骨架与角度':'Analyzing skeleton and angles',
 '图表选择':'Select chart','视频图层':'Video layers','视频回放':'Video replay','人体骨架':'Skeleton','平均举起':'Mean ascent',
 '位移轨迹图':'Bar path chart','轨迹画线':'Bar path overlay','关节骨架':'Joint overlay',
 '掉速':'Speed drop','提速':'Speed gain','回放详情与设置':'Playback details and options','本组未保留原视频。':'The source video was not saved.',
 '最快→末次':'Fastest → last','首末次':'First → last','首末掉速':'First-to-last drop','达提醒线':'Reminder reached',
 '可点选另一块片，或点「重新框选」后拖出外缘。':'Tap another plate or choose “Draw a new box” and drag around its edge.',
 '选片预览':'Plate selection preview','目标片候选':'Plate candidates','候选':'Candidate',
 '高级选项：换一帧或播放核对':'Preview another frame or play the clip',
 '请按所选片的实际外径填写。':'Enter the actual outer diameter of the selected plate.',
 '预览加载失败，请刷新页面或换一帧。':'The preview could not load. Refresh or try another frame.',
 '回看某次举起':'Review a rep','动作分段与关键帧':'Phases and keyframes',
 '训练首页':'Home','训练记录':'Log','动作对比':'Compare','偏好设置':'Settings','你的训练，保存在自己的设备或服务器。':'Your training stays on your own device or server.','你的训练，留在本机。':'Your training stays on this device.','连接分析服务…':'Connecting to local service…','新建分析':'New analysis','正在读取训练记录…':'Loading training records…','OpenVBT · 用数据看见进步':'OpenVBT · See your progress',
 '每一组，都算数。':'Make every set count.','记录动作，看懂速度，找到下一次进步。':'Record your lifts. Understand your speed. Build your next improvement.','每一次发力，':'Every effort','都有':'leaves','可循。':'to follow.','迹':'a trace','把训练视频交给 OpenVBT。':'Give OpenVBT your training video.','自动识别杠铃片，看见速度、行程和每次动作的变化。':'Automatically find the plate and see speed, range and changes across reps.','开始一组分析':'Analyze a set','让进步，有据可循。':'Progress you can see.',
 '已记录训练':'Recorded sets','每一组都会保存在本机':'Every set is saved locally','累计动作':'Total reps','已识别的向心动作':'Recognized concentric reps','训练天数':'Training days','从第一次记录开始':'Since your first record','最近平均速度':'Latest mean velocity','最近一组':'Latest set','等待第一次分析':'Waiting for your first analysis','最近训练':'Recent sets','全部记录':'All records','第一组，从这里开始':'Start with your first set','导入一段训练视频，自动生成你的第一条训练记录。':'Import a training video to create your first record.','导入第一段视频':'Import your first video',
 '训练速度趋势':'Training velocity trend','趋势动作':'Exercise for trend','同一动作积累 2 次训练后显示趋势':'Record this exercise twice to see a trend','同一动作最近 8 条 · 向心平均速度':'Last 8 sets of this exercise · Mean concentric velocity','请结合重量与动作幅度比较表现。':'Compare performance with load and range in mind.','好数据，从好机位开始':'Good data starts with camera placement','固定相机，侧面拍摄。让杠铃片尽量全程入画，一段视频记录一组训练。':'Use a fixed side view. Keep the whole plate in view. Record one set per video.','固定机位':'Fixed camera',
 '你的训练档案。':'Your training log.','分析结果自动保存。回到任何一组，重新看见细节。':'Analysis is saved automatically. Return to any set to review the details.','搜索名称或训练笔记…':'Search titles, notes or tags…','搜索训练记录':'Search training records','全部标签':'All tags','标签筛选':'Filter by tag','全部':'All','没有找到匹配记录':'No matching records','还没有训练记录':'No training records yet','试试其他关键词或动作筛选。':'Try another search or exercise filter.','导入第一段训练视频，建立你的训练档案。':'Import your first training video to build your log.','条已保存记录 · 视频与数据仅存于这台电脑':'saved records · Videos and data stay on this computer',
 '深蹲':'Squat','硬拉':'Deadlift','卧推':'Bench press','划船':'Barbell row','其他动作':'Other exercise','杠铃片':'Weight plate','重量未记录':'Load not recorded','视频画面':'video frame','训练':'Training','损失':'Loss','次数':'Reps','组':'sets','次':'reps','天':'days','日':'',
 '训练详情':'Set details','全部训练':'All training','编辑记录':'Edit record','动作次数':'Reps','完整配对':'Complete pairs','向心平均速度':'Mean concentric velocity','向心峰值速度':'Peak concentric velocity','速度损失':'Velocity loss','至少 2 次向心动作后显示':'Available with at least 2 concentric reps','已超过提醒值':'Above alert threshold','已到提醒值':'Alert threshold reached','首末次向心平均速度比较':'First vs last mean concentric velocity',
 '轨迹已生成':'Trajectory ready','自动找到杠铃片并完成像素标定。片径按':'Plate found and scale calibrated. Diameter set to','换算，请结合原视频核对。':'; check against the original video.','尚未识别出有效动作':'No valid reps recognized','请检查视频是否包含完整动作、片径是否正确，或换用更清楚的侧拍视频。':'Check complete reps and plate diameter, or use a clearer side-view video.','部分轨迹缺失':'Some tracking data is missing','有效覆盖':'Valid coverage','帧跟踪未通过。缺口已断开计算，请结合视频复核次数与边界。':'frames failed tracking. Gaps are excluded; review rep counts and boundaries in the video.',
 '当前速度':'Current velocity','当前阶段':'Current phase','视频帧':'Video frame','待播放':'Ready to play','停顿 / 调整':'Pause / setup','轨迹缺失':'Missing tracking','显示轨迹':'Show trajectory','整组轨迹':'Whole set','播放速度':'Playback speed','每次发力的速度':'Velocity of each rep','向心阶段':'Concentric phase','离心阶段':'Eccentric phase','向心':'Concentric','离心':'Eccentric','m/s · 点击某一次，跳转到对应视频位置':'m/s · Select a rep to seek to that position','最后一次':'Last rep','尚未识别有效向心阶段':'No valid concentric phase recognized','如何计算？':' formula','比较首末次向心平均速度：':'Compare the first and last mean concentric velocities:','（首次速度 − 末次速度）÷ 首次速度。':'(first velocity − last velocity) / first velocity.','结果为负值时，表示末次比首次更快。':'A negative value means the last rep was faster.','对比两次动作':'Compare two reps',
 '速度随时间变化':'Velocity over time','上行为正':'Up is positive','播放时紫色线标记当前时刻，缺失帧不会连线。':'Purple marks the current time. Missing frames are not connected.','杠铃轨迹':'Bar path','当前轮':'Current rep','动作尚未开始':'Before the first rep','播放到一次动作即可查看轨迹。':'Play to a rep to view its path.','整组':'Whole set','起始下行':'Initial descent','上行':'Up','下行':'Down','轨迹随视频画到当前位置。开始下一次时清除上一条；开启“整组轨迹”可保留已播放的轨迹。':'The path draws up to the playback position. It clears on the next rep. Choose “Whole set” to keep earlier paths.','同一次动作的上行和下行一起显示。':'See both directions for the same rep.','等比例坐标 · 网格 10 cm':'Equal scale · 10 cm grid',
 '动作分段':'Motion phases','平均速度 m/s':'Mean velocity m/s','行程 m':'ROM m','时长 s':'Duration s','没有这一方向的有效阶段':'No valid phases in this direction','离心速度保留负号；行程按绝对值展示。导出包含带符号原始字段。':'Eccentric velocities are negative. ROM is shown as magnitude; exported fields retain their signs.','训练笔记':'Training notes','给下一次训练留个提示。记录动作感受、疲劳程度，或今天的一个小进步。':'Leave a note for next time: technique, fatigue, or a small win.','编辑笔记':'Edit notes','添加笔记':'Add notes','分析耗时':'Analysis time','种子帧':'Seed frame','片径':'Plate diameter','标定':'Calibration','删除这条记录':'Delete this record',
 '上一帧':'Previous frame','下一帧':'Next frame','截取当前帧':'Save current frame','逐帧定位':'Frame position','暂停后可用键盘 ← / → 逐帧检查。帧号从 0 开始。':'Pause and use ← / → to step through frames. Frame numbers start at 0.','导出轨迹视频':'Export overlay video','停顿时长':'Pause duration','合计':'Total','底部停顿':'Bottom pause','顶部停顿':'Top pause','未检测到符合条件的阶段间停顿。':'No qualifying pause detected between phases.','只统计已识别阶段之间：速度 ≤ 0.05 m/s、持续 ≥ 0.20 s、垂直波动 ≤ 1.5 cm。缺失帧断开；不计开头调整和片尾等待。此为本版检测口径。':'Between recognized phases only: speed ≤ 0.05 m/s for ≥ 0.20 s, vertical travel ≤ 1.5 cm. Missing frames split pauses. Setup and end rests are excluded. This is this version’s definition.',
 '1RM 估算':'Estimated 1RM','用重量和做到技术力竭的次数估算；仅支持 1–10 次。未确认力竭时不生成数值，RPE 不会自动代替确认。':'Uses load and reps to technical failure (1–10 reps). Confirm failure explicitly; RPE alone does not enable the estimate.','本组重量':'Set load','有效次数':'Valid reps','本组已做到技术力竭（无法再完成一次标准动作）':'This set reached technical failure (no further standard rep possible)','100 × 重量 ÷（102.78 − 2.78 × 次数）。估算值供记录参考，不能保证下一次一定举起。':'100 × load / (102.78 − 2.78 × reps). An estimate for your log, not a guaranteed successful lift.','保存并估算':'Save and estimate','动作关键帧':'Key positions','选择动作':'Choose rep','向心起点':'Concentric start','峰值速度':'Peak velocity','向心终点':'Concentric end','向心起点、峰值速度所在帧和向心终点。点击画面跳转，下载按钮保存原始截图。':'Concentric start, peak-velocity frame and concentric end. Select an image to seek, or download the original frame.','下载关键帧':'Download keyframe',
 '需要至少两次动作':'At least two reps needed','导入包含两次以上连续动作的视频，即可比较首末次发力。':'Import a video with two or more consecutive reps to compare the first and last.','看见动作的变化。':'See how your reps change.','比较同组内两次向心动作的速度、行程与轨迹。':'Compare velocity, range and path for two concentric reps in one set.','基准动作':'Reference rep','比较动作':'Comparison rep','平均速度变化':'change in mean velocity','相比':'vs','同一组，不同的发力。':'One set. Different efforts.','按动作进度对齐，观察速度变化；轨迹以各自起点对齐。':'Velocity aligned by rep progress; paths aligned at their starting points.','选择训练记录':'Choose a training record','峰值':'Peak','速度曲线叠加':'Velocity overlay','轨迹对比':'Path comparison','仅起点对齐，未进行透视修正。':'Starting points aligned. No perspective correction.','返回这组训练':'Back to this set','% 动作进度':'% rep progress',
 '适合你的训练习惯。':'Make it fit your training.','这些偏好会保存在当前浏览器，下次打开继续使用。':'Preferences are saved in this browser for next time.','分析偏好':'Analysis preferences','默认片径用于视频中的像素到实际距离换算。':'Default plate diameter sets the pixel-to-distance scale.','默认杠铃片直径':'Default plate diameter','标准片通常为 45 cm':'Standard plates are usually 45 cm','保存原视频':'Keep original video','关闭后仍保存指标和轨迹':'Metrics and trajectories are kept when disabled','速度损失提醒值':'Velocity loss alert','超过时在记录卡片中标记':'Highlight sets above this value','达到时在记录卡片中标记':'Highlight sets at or above this value','保存偏好':'Save preferences','本机训练档案':'Local training log','训练记录和分析结果保存在这台电脑；开启保存视频时，视频一并留在本机。关闭页面或重启服务不会丢失已完成的记录。':'Records and results are stored on this computer, with videos when enabled. Completed records survive closing the page or restarting the service.','已保存训练':'Saved sets','数据导出':'Data export','每组详情内支持 CSV / JSON':'CSV / JSON available in each set','像应用一样打开':'Open like an app','可使用浏览器的“安装应用”或“添加到程序坞”。分析时需要本机服务保持运行。':'Use your browser’s Install app or Add to Dock. Analysis requires the local service to remain running.','安装 OpenVBT':'Install OpenVBT','关于数据精度':'About accuracy','自动检测与跟踪可能受遮挡、光线、机位和画面裁切影响。请检查轨迹与分段，并确认实际片径。当前版本已用深蹲、硬拉两段素材进行回归验证，其他动作仍需实拍验证。':'Occlusion, light, camera placement and cropping affect tracking. Check paths, phases and actual plate diameter. Only squat and deadlift videos have been validated; other exercises need real-video validation.',
 '显示偏好':'Display preferences','重量单位':'Load unit','界面语言':'Interface language','简体中文':'简体中文','重量按所选单位输入和显示；CSV / JSON 保留 kg 原始单位。':'Loads are entered and shown in your selected unit; CSV / JSON keep the original kg values.','保存显示偏好':'Save display preferences','动作库':'Exercise library','标签库':'Tag library','新建标签':'New tag','新建':'New','编辑':'Edit','删除':'Delete','还没有标签':'No tags yet','训练标签':'Training tags','训练动作':'Exercise','管理项目':'Manage item','名称':'Name','动作图标':'Exercise icon','保存':'Save',
 '看见这一次发力。':'See this effort clearly.','使用相机录制':'Record with camera','拍摄摆位指南':'Camera placement guide','仅深蹲 / 硬拉已有实拍验证；其他动作请先核对轨迹。':'Only squat / deadlift have real-video validation. Review paths for other exercises.','拖入视频，或点击选择':'Drop a video or select a file','MP4 / MOV / WEBM · 最大 512 MB':'MP4 / MOV / WEBM · Up to 512 MB','固定机位，让杠铃片尽量完整入画':'Fix the camera and keep the whole plate in view','重量':'Load','选填':'optional','例如 80':'e.g. 80','记录名称':'Record title','例如 深蹲 · 工作组':'e.g. Squat · Working set','分析选项':'Analysis options','杠铃片实际直径':'Actual plate diameter','动作顺序':'Phase order','自动判断':'Automatic','先下放（深蹲 / 卧推）':'Lower first (squat / bench press)','先举起（硬拉 / 划船）':'Lift first (deadlift / row)','先举起（硬拉）':'Lift first (deadlift)','默认按 45 cm 标准片换算；使用小片时，请填写实际直径。像素标定会自动完成。':'Default scale uses a 45 cm plate. Enter the actual diameter for smaller plates. Pixel calibration is automatic.','保留视频，方便回看与播放联动':'Keep video for synchronized playback','开始分析':'Start analysis','自动找片 → 分析动作 → 保存训练记录':'Find plate → Analyze motion → Save record','正在上传…':'Uploading…','编辑训练记录':'Edit training record','主观用力程度':'Perceived effort','记下今天的状态、动作感受…':'Note how you felt and how the reps moved…','保存修改':'Save changes','删除这条训练记录？':'Delete this training record?','这会删除本机保存的分析结果及关联视频，无法撤销。':'This deletes the local results and related video. It cannot be undone.','保留记录':'Keep record','确认删除':'Delete record','关闭':'Close',
 '录制一组训练':'Record a training set','相机固定在身体侧面，与杠铃运动平面平行。杠铃片全程入画，头顶和地面都留余量。':'Fix the camera at your side, parallel to the bar’s movement plane. Keep the plate visible with room above and below.','杠铃片运动区域':'Plate motion area','正在请求相机权限…':'Requesting camera access…','建议一段视频记录一组。录制上限 3 分钟 / 512 MB。分析需要本机服务。':'Record one set per video. Limit: 3 minutes / 512 MB. Analysis requires the local service.','开始录制':'Start recording','停止并分析':'Stop and analyze','固定相机，选择身体正侧面，避免手持与斜拍。':'Use a fixed camera directly at your side; avoid handheld and angled views.','让整片杠铃片在动作最高、最低处都完整入画，周围留一点余量。':'Keep the whole plate visible at both ends of the lift, with some margin.','选择光线充足、杠铃片和背景有反差的位置，避免逆光和遮挡。':'Use good light and contrast between the plate and background. Avoid backlighting and occlusion.','一段视频录一组；开练前站稳，结束后稍等再停录。':'Record one set. Settle before lifting and wait briefly before stopping.','填写杠铃片实际直径；当前仅深蹲、硬拉有实拍回归验证。':'Enter the actual plate diameter. Only squat and deadlift have real-video regression validation.','这是摆位引导。录制后仍需检查自动生成的轨迹。':'This is placement guidance. Review the generated path after recording.',
 '相机已就绪':'Camera ready','正在录制，请完成一组训练':'Recording — complete your set','正在保存录像…':'Saving recording…','相机已断开，请重新打开录制。':'Camera disconnected. Reopen recording.','相机权限未开启，请在浏览器设置允许相机，或改用上传视频。':'Camera permission denied. Allow camera access in browser settings or upload a video.','未找到可用相机，请连接相机或上传视频。':'No camera found. Connect one or upload a video.','无法打开相机，请检查设备是否被其他应用占用。':'Cannot open camera. Check whether another app is using it.','当前浏览器不支持相机录制，请使用本机 Chrome / Safari，或上传已拍视频。':'Camera recording is unavailable. Use local Chrome / Safari or upload a video.','录制失败，请重新打开相机。':'Recording failed. Reopen the camera.','录制内容为空或超过 512 MB，请重新录制':'Recording is empty or exceeds 512 MB. Please record again.','录制已完成，确认动作和片径后开始分析':'Recording ready. Confirm exercise and diameter, then start analysis','当前浏览器无法启动录制，请上传已拍视频。':'Recording could not start. Upload a recorded video.',
 '轨迹视频已生成':'Overlay video ready','下载 MP4':'Download MP4','正在导出轨迹视频':'Exporting overlay video','视频正在后台导出，可继续查看训练记录':'Video exports in the background. You can continue reviewing sets','轨迹视频已生成，可在本组详情下载':'Overlay ready. Download it from this set’s details','已保存':'Saved','估算已保存':'Estimate saved','偏好已保存':'Preferences saved','训练记录已保存':'Record saved','训练记录已删除':'Record deleted','分析进度':'Analysis progress','这次分析未完成。':'Analysis did not finish.','让每一帧，变成有用的数据。':'Turn each frame into useful data.','分析在本机后台进行，完成后会自动保存。':'Analysis runs locally in the background and saves automatically.','正在读取分析任务':'Loading analysis task','稍等片刻，正在同步任务状态。':'Syncing task status. Please wait.','返回训练首页':'Back to home','可继续浏览其他记录，结果会自动保存。':'Continue reviewing other records; results will save automatically.','分析未完成':'Analysis incomplete','移除此记录':'Remove record','正在打开训练记录…':'Opening training record…','暂时无法打开':'Unable to open','本机分析就绪':'Local analysis ready','服务未连接':'Service disconnected','模型加载失败':'Model failed to load','正在加载分析模型':'Loading analysis model','等待分析':'Queued','开始分析':'Start analysis','分析完成':'Analysis complete','正在保存训练记录':'Saving training record','已加入分析队列，结果会自动保存':'Queued for analysis. Results save automatically','已就绪':'Ready','没有这一方向的有效阶段':'No valid phases in this direction'
 };
 Object.assign(dictionary,{
 '先确认，你要跟踪哪一片。':'First, confirm the plate to track.',
 '确认目标与实际直径后，再开始分析这组训练。':'Confirm the target and its actual diameter before analysis.',
 '选择训练中的杠铃片':'Choose the plate used in this lift',
 '请选择随杠铃运动的片，不要选架子上的备用片。点选候选框，或从一个角拖到另一个角，框住整块片的外缘。':'Choose the plate moving with the bar, avoiding stored plates on the rack. Tap a candidate or drag a box around the whole plate.',
 '正在加载预览…':'Loading preview…','重新框选':'Draw a new box',
 '当前使用首帧兼容流程；请在第 0 帧确认。':'First-frame compatibility mode: confirm frame 0.',
 '换一帧看清楚':'Choose a clearer frame','读取此帧':'Load frame',
 '播放原视频，核对哪块片在运动':'Play the video to check which plate moves',
 '这块片，多大？':'How large is this plate?',
 '直径指这块杠铃片的实际外径。标准片常见为 45 cm，小片请填写实测值。':'Enter the actual outer diameter of this plate. Standard plates are often 45 cm; measure smaller plates.',
 '所选杠铃片实际直径':'Actual diameter of the selected plate',
 '45 cm 是默认值，请核对所选片，不能由画面自动确定实际尺寸。':'45 cm is a default. Verify this plate; its actual size cannot be determined from the image alone.',
 '我确认橙框选中的是训练时随杠铃运动的片，且框住了完整外缘。':'I confirm the orange box surrounds the whole plate moving with the bar.',
 '我已核对所选片的实际直径，与上方填写一致。':'I checked this plate’s actual diameter and the value above is correct.',
 '确认并开始分析':'Confirm and start analysis','请先确认目标与实际直径。':'First confirm the target and its actual diameter.',
 '稍后确认，返回首页':'Confirm later; back to home','取消并删除本次导入':'Cancel and delete this import',
 '正在提交，请稍候…':'Submitting…','请等待预览加载完成。':'Wait for the preview to load.',
 '请先选中或框出训练中的杠铃片。':'Select or draw a box around the plate used in this lift.',
 '请分别确认训练目标与实际直径。':'Confirm both the target and its actual diameter.',
 '已核对，可开始分析。':'Checked and ready to analyze.',
 '未选目标，请点候选框或拖出完整外缘。':'No target selected. Tap a candidate or draw the outer boundary.',
 '预览加载失败，请刷新页面或换一帧。':'Preview failed to load. Refresh or choose another frame.',
 '尚需你核对确认':'Requires your confirmation','橙框':'Orange box','候选':'Candidate',
 '等待你确认目标与直径':'Waiting for target and diameter confirmation',
 '已准备选片预览，尚未开始分析。':'Plate preview is ready. Analysis has not started.',
 '确认杠铃片与直径':'Confirm plate and diameter','取消导入':'Cancel import',
 '自动推荐目标，再由我确认':'Suggest a target for me to confirm',
 '首帧确认（首帧跟踪模式）':'Confirm first frame (frame-0 tracking)',
 '下一步先预览选片，确认训练中的杠铃片和实际直径后，才会开始分析。':'Next, preview and confirm the training plate and its actual diameter. Analysis starts only after confirmation.',
 '下一步：确认杠铃片':'Next: confirm the plate','预览选片 → 确认目标与直径 → 分析动作':'Preview plate → Confirm target and diameter → Analyze',
 '正在读取选片预览…':'Loading plate preview…','确认训练目标':'Confirm training target',
 '目标与片径已确认，开始分析':'Target and diameter confirmed. Starting analysis.',
 '正在准备选片预览，确认后才会开始分析':'Preparing plate preview. Analysis will start after confirmation.',
 '正在寻找候选杠铃片，请稍后确认':'Finding candidate plates for your confirmation',
 '请确认训练中的杠铃片和实际直径':'Confirm the training plate and its actual diameter',
 '选片与片径已确认，等待分析':'Plate and diameter confirmed; queued for analysis',
 '录制已完成，下一步确认目标与实际直径':'Recording ready. Next, confirm the target and its actual diameter',
 '已确认的训练目标':'Confirmed training target','请核对建议目标':'Check the suggested target',
 '从首帧选片并跟踪':'Choose a plate in the first frame',
 '从视频开头跟踪，请确认首帧中的目标。':'Tracking from the start: confirm the target in the first frame.',
 '橙框内是当前选择，请核对它是否随杠铃运动。':'The orange box is your current selection. Check that it moves with the bar.'
 });
 Object.assign(dictionary,{
 '训练战报':'Training card','查看今日训练战报':'See today’s training card',
 '录得不好？可删除整条，或只删视频。':'Bad recording? Delete the record or just its video.',
 '批量管理':'Manage records','完成管理':'Done managing','选择当前结果':'Select visible results',
 '已选择':'Selected','条 · 最多 100 条':'records · Up to 100','删除所选':'Delete selected',
 '首末损失':'First-to-last drop','删除训练数据？':'Delete training data?',
 '删除这条训练数据？':'Delete this training data?','条数据？':'records?',
 '删除整条记录':'Delete whole record',
 '删除本机的指标、轨迹、原视频与已生成的导出视频。':'Remove local metrics, paths, source video and generated exports.',
 '只删视频，保留分析':'Delete video, keep analysis',
 '移除本机原视频、预览图和导出视频，保留指标、轨迹和笔记。':'Remove local source video, preview and exports. Keep metrics, paths and notes.',
 '无法撤销。已另存或分享出去的副本不会被删除。':'Cannot be undone. Copies saved or shared elsewhere remain.',
 '启用个人速度下降提醒':'Enable a personal speed-drop reminder',
 '默认关闭，由你决定是否启用':'Off by default; enable it if useful to you',
 '提醒比较口径':'Reminder comparison','首次 → 末次':'First → last','最快 → 末次':'Fastest → last',
 '我的提醒值':'My reminder value',
 '这是个人偏好，不是统一疲劳或停组标准':'A personal preference, not a universal fatigue or stop rule',
 '已填入下一组草案 · 本组余力请重新记录。':'Next-set draft filled in. Report RIR again for the new set.',
 '清除草案':'Clear draft','每次最多选择 100 条':'Select up to 100 records at a time',
 '视频已删除，分析结果已保留':'Video deleted; analysis retained','所选训练记录已删除':'Selected training records deleted',
 '视频正在加载，请稍后再试':'Video is loading. Try again shortly.',
 '每次最多管理 100 条，请缩小筛选范围':'Manage up to 100 records at a time. Narrow your filter.'
 });
 Object.assign(dictionary,{
 '没有视频？先体验一组。':'No video? Try a real set.',
 '离线实拍素材':'Offline sample clips',
 '从内置视频开始，亲手确认杠铃片，再看速度、动作对比和关节。每次都会在本机重新分析。':'Start with a bundled clip, confirm the plate, then explore speed, rep comparisons and joints. Each run is analyzed locally.',
 '约 19 秒 · 多次连续动作，适合体验首末次对比':'About 19 seconds · Multiple reps for first-to-last review',
 '约 14 秒 · 一次完整动作，适合体验杠铃轨迹':'About 14 seconds · One complete rep for bar-path review',
 '用这段体验全流程':'Try the complete workflow',
 '第一次用？按这 4 步体验':'First time? Follow these four steps',
 '选择示例，检查橙框是否选中随杠铃运动的片；示例片径为 45 cm，分别确认目标与直径。':'Choose a sample. Check that the orange box surrounds the moving plate. Sample plate diameter: 45 cm. Confirm target and diameter separately.',
 '分析完成后播放视频，看上行蓝线、下行橙线，以及每次动作的速度与行程。':'Play the analyzed clip to see blue ascent and orange descent paths, plus velocity and range for each rep.',
 '打开“人体骨架与角度”，核对训练者的活动范围，确认后分析。':'Open “Body landmarks and angles”, check the lifter’s full movement region, then confirm and analyze locally.',
 '暂停后点“纠正本帧关键点”，放大腿脚，拖动错位点并核对保存。深蹲示例还可以并排比较首末次。':'Pause and choose “Correct frame landmarks”. Zoom in, adjust misplaced markers, check and save. The squat clip also supports first-to-last comparison.',
 '示例结果会像自己的训练一样保存，也可以在训练记录中删除。':'Sample results are saved like your own sets and can be deleted from the training log.',
 '示例画面':'sample frame'
 });
 Object.assign(dictionary,{
 '导入训练视频':'Import training video','用一段训练视频，回看每次举起的速度和轨迹。':'Use a training clip to review the speed and path of each lift.',
 '名称、标签与动作细节':'Name, tags & lift details','高级分析设置':'Advanced analysis settings','更换目标或预览帧':'Change plate or preview frame',
 '橙框要框住整片':'Frame the entire plate','选错了，点另一块片或重新拖框。':'Tap another plate or draw a new box to change the selection.','关闭提示':'Dismiss notification',
 '核对直径并开始':'Confirm diameter and start','填写实际外径。45 cm 是默认值。':'Enter the actual outer diameter. The default is 45 cm.',
 '橙框选中了训练用的杠铃片，外缘完整。':'The orange box surrounds the entire plate used in the lift.','上方直径与所选杠铃片一致。':'The diameter above matches the selected plate.',
 '已选中橙框内的片。':'The plate inside the orange box is selected.','本组概览':'Set overview','已记录一次举起':'One lift recorded','首次和末次一样快':'First and last lifts have the same speed',
 '这组数据需要核对':'Check this set’s data','查看需要核对的地方':'See what to check','已完成分析':'Analysis complete','平均举起速度':'Mean lifting speed','动作次数':'Reps',
 '回看每次举起':'Replay each lift','尚未识别出可回看的动作。':'No lifts to replay yet.','并排回看首末次':'Compare first and last','对比已保存指标':'Compare saved metrics','播放设置':'Playback options','轨迹设置':'Path options','逐帧查看与截图':'Frame review and screenshot','拖动定位画面':'Seek to a frame','逐帧查看':'Step through frames','后退一帧':'Back one frame','前进一帧':'Forward one frame','下载当前画面':'Download still image',
 '详细数据':'Detailed data','速度曲线、轨迹、动作分段':'Velocity curve, path and phases','完整动作配对':'Complete reps','训练解读与下一组':'Set review and next set','复盘建议、组间计划':'Review and set planning',
 '记录与导出':'Record and export','训练笔记、视频导出、数据管理':'Notes, video export and data management','选片与数据质量':'Plate selection and data quality',
 '并排回看两次动作':'Compare two lifts','查看详细对比':'View comparison details','指标':'Metric','举起时间':'Lift duration','杠铃行程':'Bar travel','已达到你的速度下降提醒值':'Your velocity drop alert was reached','举起峰值速度':'Peak lifting speed','举起':'Lift','下放':'Lower'
 });
 Object.assign(dictionary,{
  '训练战报':'Report','本机就绪':'Ready offline','速度趋势':'Velocity trend',
  '内置实拍示例':'Sample videos','展开试玩':'Show samples','体验这段':'Try this clip',
  '约 19 秒 · 多次对比与掉速':'About 19 s · compare reps and speed drop',
  '约 14 秒 · 单次轨迹与姿态':'About 14 s · single-rep path and pose',
  '批量管理':'Manage','一键清理':'Clear all','条分析未完成':' unfinished',
  '待确认':'Pending','选片预览已就绪，确认后开始分析':'Preview ready. Confirm to start analysis.',
  '去选片':'Select plate','展开':'Expand','动作参考角度':'Reference angles','动作技术分析':'Movement mechanics',
  '均速变化':'Mean speed','行程差':'Travel diff','举起耗时':'Lift time',
  '详细速度曲线与轨迹叠图':'Detailed velocity & path overlay',
  '选择训练记录':'Choose a set','比较动作':'Comparison rep','基准动作':'Baseline rep',
  // Built-in example titles & backend messages
  '深蹲 · 5 次':'Squat · 5 reps','硬拉 · 1 次':'Deadlift · 1 rep',
  '深蹲 · 训练组':'Squat · Set','硬拉 · 训练组':'Deadlift · Set','卧推 · 训练组':'Bench · Set','划船 · 训练组':'Row · Set','其他动作 · 训练组':'Other · Set',
  '检测模型未能加载，请检查模型和 Python 环境。':'Detection model failed to load. Check the model and Python environment.',
  '无法读取视频，请换用常见 MP4 编码。':'Could not read the video. Try a standard MP4 encoding.',
  '无法读取视频':'Could not read the video.','确认帧超出视频范围':'Confirmation frame is out of range.',
  '无法读取视频尺寸、帧数或帧率':'Could not read video size, frame count, or frame rate.',
  '预览帧超出视频范围':'Preview frame is out of range.','首帧兼容流程只能确认第 0 帧':'First-frame mode only supports confirming frame 0.',
  '无法读取预览帧，请换一帧或重新导入视频。':'Could not read the preview frame. Try another frame or re-import.',
  '无法保存选片预览':'Could not save plate preview.','这份训练档案已经由另一个 OpenVBT 服务打开。':'This training archive is already open in another OpenVBT instance.',
  '分析队列已满，请稍后重试。':'Analysis queue is full. Try again shortly.','分析队列已满，请稍后重试':'Analysis queue is full. Try again shortly.',
  'WEBM 相机视频需要 ffmpeg 预处理，请安装后重试。':'WEBM camera clips require ffmpeg preprocessing. Install ffmpeg and try again.',
  '正在整理相机视频':'Preparing camera video','相机视频预处理失败，请重新录制或改用 MP4 视频。':'Camera video preprocessing failed. Record again or upload an MP4.',
  '请选择 1–100 条记录和有效的删除方式':'Select 1–100 records and a valid deletion mode.',
  '部分记录已不存在，请刷新后重试':'Some records no longer exist. Refresh and try again.',
  '请等所选记录的分析或视频导出完成后再删除':'Wait for analysis or export to finish before deleting.',
  '尚未完成的记录请使用删除整条记录':'Delete the entire record for incomplete sets.',
  '重量或 RPE 超出有效范围':'Load or RPE is out of range.','标签无效':'Invalid tag.',
  '力竭确认无效':'Invalid failure confirmation.','估算次数须为 1–10 的整数':'Estimated reps must be a whole number from 1 to 10.',
  '训练目标、发力方式或进阶规则无效':'Invalid goal, lifting intent, or progression rule.',
  '训练计划须填写有效整数':'Training plan values must be whole numbers.','RIR、计划次数或休息时间超出范围':'RIR, planned reps, or rest time is out of range.',
  '请同时填写目标余力上下限':'Enter both minimum and maximum target RIR.','目标余力下限不能大于上限':'Minimum target RIR cannot exceed maximum.',
  '单次加重须大于 0 且不超过 25 kg':'Load increment must be between 0 and 25 kg.','请填写你希望每次增加的重量':'Enter the load increment to add each time.',
  '文件不存在或未保留视频':'File not found or source video was not kept.','日期或时区无效':'Invalid date or timezone.',
  '本组未保留视频':'Source video was not kept for this set.','帧号超出范围':'Frame number is out of range.',
  '无法读取这一帧':'Could not read this frame.','截图失败':'Failed to capture frame.',
  '没有这条记录':'Record not found.','视频导出尚未完成':'Video export is not finished yet.',
  '没有已完成的训练记录':'No completed training record found.','分析尚未完成':'Analysis is not finished yet.',
  '未知接口':'Unknown endpoint.','越界路径':'Invalid path.','导出格式无效':'Invalid export format.',
  '请从本机应用页面操作':'Please perform this action from the local app page.',
  '请求大小无效':'Invalid request size.','请求格式无效':'Invalid request format.',
  '请先完成人体分析':'Complete pose analysis first.','原视频不可用，不能校正画面':'Source video unavailable; cannot correct frame.',
  '原视频不可用，不能新增画面确认':'Source video unavailable; cannot add frame confirmation.',
  '请先补齐计划、余力并核对本组数据':'Fill in plan and RIR and verify this set first.',
  '此任务不在选片确认阶段，请刷新页面。':'This job is not awaiting plate confirmation. Refresh the page.',
  '帧号须为整数':'Frame number must be an integer.','请分别确认训练中的杠铃片和这块片的实际直径':'Confirm both the moving plate and its actual diameter.',
  '预览已更新，请重新核对选片。':'Preview updated. Please re-check the plate selection.',
  '杠铃片直径须在 5–200 cm 之间':'Plate diameter must be between 5 and 200 cm.','杠铃片直径须在 0.05–2 m 之间':'Plate diameter must be between 5 and 200 cm.',
  '请框选杠铃片完整外缘':'Draw a box around the entire plate edge.','杠铃片确认框超出画面或尺寸无效':'Plate box is out of bounds or invalid.',
  '动作顺序或跟踪方式无效':'Invalid phase order or tracking mode.','本机未配置示例视频':'No sample videos bundled on this device.',
  '请选择一个视频':'Please choose a video.','视频超过 512 MB 上限':'Video exceeds the 512 MB limit.',
  '视频上传未完成，请重试':'Video upload did not finish. Try again.','杠铃片确认框无效':'Invalid plate box.',
  '首帧跟踪模式需要确认视频首帧的杠铃片框':'First-frame mode requires confirming the plate box on frame 0.',
  '仅保存本组记录与轨迹，方便后续回看':'Save metrics and path for later review',
  '找片方式':'Plate detection','RPE · 选填':'RPE · optional','· 选填':'· optional',
  'OpenVBT · 训练分析':'OpenVBT · Training analysis',
  '填写本组重量':'Log set load','常用重量':'Quick load presets','本组重量':'Set load',
  '例如 100':'e.g. 100','填写后自动解锁杠铃功率、战报 1RM 估算与跨组同重量匹配。':'Unlocks power estimate, Report 1RM & same-load compare.',
  '清除重量':'Clear load','保存重量':'Save load'
 });
 const keys=Object.keys(dictionary).sort((a,b)=>b.length-a.length);
 const expression=new RegExp(keys.map(x=>x.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')).join('|'),'g');
 function text(value){return value.replace(/末次比首次(慢|快) ([\d.]+)%/g,(_,direction,percent)=>`Last lift ${percent}% ${direction==='慢'?'slower':'faster'}`).replace(/第\s*(\d+)\s*次/g,'Rep $1').replace(/第\s*(\d+)\s*轮/g,'Cycle $1').replace(/(\d+)\s*帧/g,'$1 frames').replace(expression,key=>dictionary[key]).replace(/逐帧/g,'Frame-by-frame');}
 const han=/[\u3400-\u9fff]/;
 const excluded='script,style,[translate="no"],textarea';
 const attrs=['placeholder','aria-label','alt'];
 const selector=attrs.map(attr=>'['+attr+']').join(',');
 function translateText(node){
  if(!han.test(node.data)||node.parentElement?.closest(excluded))return;
  const next=text(node.data);
  if(next!==node.data&&!han.test(next))node.data=next;
 }
 function translateAttributes(el){
  if(el.closest(excluded))return;
  for(const attr of attrs){
   const value=el.getAttribute(attr);
   if(!value||!han.test(value))continue;
   const next=text(value);
   if(next!==value&&!han.test(next))el.setAttribute(attr,next);
  }
 }
 function apply(root=document.body){
  if(root.nodeType===Node.TEXT_NODE){translateText(root);return;}
  if(root.nodeType!==Node.ELEMENT_NODE||root.closest(excluded))return;
  const walker=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);
  let node;
  while((node=walker.nextNode()))translateText(node);
  if(root.matches(selector))translateAttributes(root);
  root.querySelectorAll(selector).forEach(translateAttributes);
 }
 window.OpenVBTI18n={language,text,apply};
 document.addEventListener('DOMContentLoaded',()=>{
  apply();
  new MutationObserver(records=>{
   for(const change of records){
    if(change.type==='characterData')translateText(change.target);
    else change.addedNodes.forEach(node=>{if(node.isConnected)apply(node);});
   }
  }).observe(document.body,{childList:true,subtree:true,characterData:true});
 });
})();
