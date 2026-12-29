/**
 * SkillForge AI — Phase 4 Voice Studio (LISTEN -> SPEAK -> UNDERSTAND -> EVALUATE -> RESPOND)
 * Uses browser MediaRecorder API, existing /api/ai/transcribe, /api/ai/speak, and
 * Phase 3 /api/learning/topics/<id>/evaluate endpoints.
 * Safe textContent DOM creation only — zero unsafe innerHTML.
 */

(function () {
    "use strict";

    const MAX_TTS_CHARS = 2500;
    const RECORD_CANDIDATES = [
        { mimeType: "audio/webm;codecs=opus", ext: "webm", uploadMime: "audio/webm" },
        { mimeType: "audio/webm", ext: "webm", uploadMime: "audio/webm" },
        { mimeType: "audio/ogg;codecs=opus", ext: "ogg", uploadMime: "audio/ogg" },
        { mimeType: "audio/mp4", ext: "mp4", uploadMime: "audio/mp4" },
        { mimeType: "audio/wav", ext: "wav", uploadMime: "audio/wav" },
    ];

    const state = {
        topics: [],
        activeTopicId: null,
        activeAssessment: null,
        activeQuestionIndex: 0,
        lastEvaluation: null,
        lastExplanation: null,
        lastExplanationLang: "en-IN",
        ttsLanguages: ["en-IN"],
        sttLanguages: ["unknown", "en-IN", "te-IN", "hi-IN"],
        recommendedSpeakers: {},
        defaultSpeaker: "",
        mediaRecorder: null,
        mediaStream: null,
        audioChunks: [],
        recordingMime: null,
        timerHandle: null,
        startedAt: 0,
        currentBlobUrl: null,
        isBusy: false,
    };

    /* ----------------------------------------------------------------------
       Pure helpers (exposed for automated verification too)
       ---------------------------------------------------------------------- */
    function formatDuration(seconds) {
        const safe = Math.max(0, Math.floor(Number(seconds) || 0));
        const mm = String(Math.floor(safe / 60)).padStart(2, "0");
        const ss = String(safe % 60).padStart(2, "0");
        return `${mm}:${ss}`;
    }

    function selectSupportedMimeType(mediaRecorderCtor) {
        const Recorder = mediaRecorderCtor || (typeof MediaRecorder !== "undefined" ? MediaRecorder : null);
        if (!Recorder) return null;
        if (typeof Recorder.isTypeSupported !== "function") {
            return RECORD_CANDIDATES[1];
        }
        for (let i = 0; i < RECORD_CANDIDATES.length; i += 1) {
            if (Recorder.isTypeSupported(RECORD_CANDIDATES[i].mimeType)) {
                return RECORD_CANDIDATES[i];
            }
        }
        return null;
    }

    function mapToTtsLanguage(lang, supported) {
        const list = Array.isArray(supported) && supported.length ? supported : ["en-IN"];
        const normalized = String(lang || "en-IN").trim();
        if (list.includes(normalized)) return normalized;
        if (normalized === "te-en" && list.includes("te-IN")) return "te-IN";
        if (normalized === "hi-en" && list.includes("hi-IN")) return "hi-IN";
        return list.includes("en-IN") ? "en-IN" : list[0];
    }

    function mapToSttLanguage(lang, supported) {
        const list = Array.isArray(supported) && supported.length ? supported : ["unknown"];
        const normalized = String(lang || "unknown").trim();
        if (list.includes(normalized)) return normalized;
        if (normalized === "te-en" && list.includes("te-IN")) return "te-IN";
        if (normalized === "hi-en" && list.includes("hi-IN")) return "hi-IN";
        return "unknown";
    }

    function buildSpokenExplanationText(exp) {
        if (!exp || typeof exp !== "object") return "";
        const parts = [];
        if (exp.simple_explanation) parts.push(String(exp.simple_explanation).trim());
        if (exp.short_recap) parts.push(`Quick recap: ${String(exp.short_recap).trim()}`);
        const combined = parts.join(" ");
        return combined.length > MAX_TTS_CHARS ? `${combined.slice(0, MAX_TTS_CHARS - 3)}...` : combined;
    }

    function buildSpokenFeedbackText(result) {
        if (!result || typeof result !== "object") return "";
        if (result.feedback_text && String(result.feedback_text).trim()) {
            const raw = String(result.feedback_text).trim();
            return raw.length > MAX_TTS_CHARS ? `${raw.slice(0, MAX_TTS_CHARS - 3)}...` : raw;
        }
        const parts = [];
        const score = Number(result.overall_score);
        if (!Number.isNaN(score)) {
            parts.push(`You scored ${score} out of 100.`);
        }
        if (result.concept_coverage) {
            parts.push(String(result.concept_coverage).trim());
        }
        if (Array.isArray(result.missing_concepts) && result.missing_concepts.length) {
            const topMissing = result.missing_concepts.slice(0, 2).join(" and ");
            parts.push(`You can strengthen your answer by covering ${topMissing}.`);
        }
        if (Array.isArray(result.improvement_suggestions) && result.improvement_suggestions.length) {
            parts.push(`Next step: ${String(result.improvement_suggestions[0]).trim()}`);
        }
        const combined = parts.join(" ");
        return combined.length > MAX_TTS_CHARS ? `${combined.slice(0, MAX_TTS_CHARS - 3)}...` : combined;
    }

    window.SkillForgeVoiceHelpers = {
        formatDuration,
        selectSupportedMimeType,
        mapToTtsLanguage,
        mapToSttLanguage,
        buildSpokenExplanationText,
        buildSpokenFeedbackText,
    };

    /* ----------------------------------------------------------------------
       DOM helpers
       ---------------------------------------------------------------------- */
    function createEl(tag, className, text) {
        const el = document.createElement(tag);
        if (className) el.className = className;
        if (text !== undefined && text !== null) el.textContent = String(text);
        return el;
    }

    function showBanner(type, message) {
        const err = document.getElementById("vsErrorBanner");
        const ok = document.getElementById("vsSuccessBanner");
        if (err) {
            err.textContent = "";
            err.classList.add("is-hidden");
        }
        if (ok) {
            ok.textContent = "";
            ok.classList.add("is-hidden");
        }
        if (!message) return;
        const target = type === "error" ? err : ok;
        if (target) {
            target.textContent = message;
            target.classList.remove("is-hidden");
        }
    }

    function setVoiceState(label, variant) {
        const pill = document.getElementById("vsStateBadge");
        const text = document.getElementById("vsStateText");
        if (text) text.textContent = label;
        if (pill) {
            pill.classList.toggle("is-ready", variant === "ready" || variant === "done");
            pill.classList.toggle("is-missing", variant === "recording" || variant === "busy");
        }
    }

    function setBtnLoading(btn, loading, loadingText, defaultText) {
        if (!btn) return;
        btn.disabled = loading;
        const label = btn.querySelector(".btn-label");
        const spinner = btn.querySelector(".btn-spinner");
        if (label) label.textContent = loading ? loadingText : defaultText;
        if (spinner) spinner.classList.toggle("is-hidden", !loading);
    }

    async function apiFetch(url, options) {
        const isForm = options && options.body instanceof FormData;
        const headers = isForm ? {} : { "Content-Type": "application/json" };
        const response = await fetch(url, {
            credentials: "same-origin",
            ...options,
            headers: { ...headers, ...(options && options.headers ? options.headers : {}) },
        });
        return response;
    }

    /* ----------------------------------------------------------------------
       Audio playback & strict Blob URL cleanup
       ---------------------------------------------------------------------- */
    function releaseAudioUrl() {
        const audio = document.getElementById("vsAudioElement");
        if (audio) {
            audio.pause();
            audio.removeAttribute("src");
            audio.load();
        }
        if (state.currentBlobUrl) {
            URL.revokeObjectURL(state.currentBlobUrl);
            state.currentBlobUrl = null;
        }
        const stopExpBtn = document.getElementById("leStopExplanationBtn");
        if (stopExpBtn) stopExpBtn.classList.add("is-hidden");
    }

    function updateAudioControls(statusText, playLabel) {
        const statusEl = document.getElementById("vsAudioStatus");
        const playBtn = document.getElementById("vsPlayPauseBtn");
        if (statusEl && statusText) statusEl.textContent = statusText;
        if (playBtn && playLabel) playBtn.textContent = playLabel;
    }

    async function speakText(text, preferredLanguage, title, triggerBtn, defaultBtnLabel) {
        const cleanText = String(text || "").trim();
        if (!cleanText) {
            showBanner("error", "There is no text available to read aloud yet.");
            return;
        }

        const speakerSelect = document.getElementById("vsSpeakerSelect");
        const selectedSpeaker = (speakerSelect && speakerSelect.value) || state.defaultSpeaker || "";
        const ttsLang = mapToTtsLanguage(preferredLanguage, state.ttsLanguages);

        if (!selectedSpeaker) {
            showBanner(
                "error",
                "Select a verified Bulbul v4 Flash voice persona or set SARVAM_TTS_SPEAKER in .env to enable audio playback."
            );
            return;
        }

        showBanner("", "");
        setBtnLoading(triggerBtn, true, "Generating audio...", defaultBtnLabel);
        setVoiceState("Synthesizing", "busy");
        try {
            const resp = await apiFetch("/api/ai/speak", {
                method: "POST",
                body: JSON.stringify({
                    text: cleanText,
                    language_code: ttsLang,
                    speaker: selectedSpeaker,
                    output_audio_codec: "wav",
                }),
            });

            if (!resp.ok) {
                let errMsg = "Could not generate spoken audio.";
                try {
                    const errJson = await resp.json();
                    errMsg = errJson.message || errMsg;
                } catch (_err) {
                    // keep safe default
                }
                showBanner("error", errMsg);
                setVoiceState("Ready", "ready");
                return;
            }

            const audioBlob = await resp.blob();
            if (!audioBlob || audioBlob.size === 0) {
                showBanner("error", "Received empty audio from text-to-speech service.");
                setVoiceState("Ready", "ready");
                return;
            }

            releaseAudioUrl();
            state.currentBlobUrl = URL.createObjectURL(audioBlob);

            const audio = document.getElementById("vsAudioElement");
            const bar = document.getElementById("vsAudioBar");
            const titleEl = document.getElementById("vsAudioTitle");
            const stopExpBtn = document.getElementById("leStopExplanationBtn");

            if (titleEl) titleEl.textContent = title || "Audio Playback";
            if (bar) bar.classList.remove("is-hidden");
            if (stopExpBtn && title === "Learning Explanation") {
                stopExpBtn.classList.remove("is-hidden");
            }
            if (audio) {
                audio.src = state.currentBlobUrl;
                try {
                    await audio.play();
                    updateAudioControls(`Playing (${ttsLang} · ${selectedSpeaker})`, "Pause");
                } catch (_playErr) {
                    updateAudioControls("Audio ready — click Play to listen.", "Play");
                }
            }
            setVoiceState("Ready", "ready");
        } catch (_err) {
            showBanner("error", "Network error while generating spoken audio.");
            setVoiceState("Ready", "ready");
        } finally {
            setBtnLoading(triggerBtn, false, "Generating audio...", defaultBtnLabel);
        }
    }

    /* ----------------------------------------------------------------------
       Capabilities & topic syncing
       ---------------------------------------------------------------------- */
    function populateSpeakerOptions(langCode) {
        const speakerSelect = document.getElementById("vsSpeakerSelect");
        if (!speakerSelect) return;
        speakerSelect.textContent = "";

        const matched = state.recommendedSpeakers[langCode] || [];
        const allSpeakers = [];
        const seen = new Set();

        if (state.defaultSpeaker) {
            allSpeakers.push({ id: state.defaultSpeaker, label: `${state.defaultSpeaker} (env default)` });
            seen.add(state.defaultSpeaker);
        }
        matched.forEach(function (sp) {
            if (!seen.has(sp)) {
                allSpeakers.push({ id: sp, label: sp });
                seen.add(sp);
            }
        });
        Object.keys(state.recommendedSpeakers).forEach(function (code) {
            (state.recommendedSpeakers[code] || []).forEach(function (sp) {
                if (!seen.has(sp)) {
                    allSpeakers.push({ id: sp, label: `${sp} (${code})` });
                    seen.add(sp);
                }
            });
        });

        if (!allSpeakers.length) {
            const opt = createEl("option", "", "No voice persona configured");
            opt.value = "";
            speakerSelect.appendChild(opt);
            return;
        }

        allSpeakers.forEach(function (item) {
            const opt = createEl("option", "", item.label);
            opt.value = item.id;
            speakerSelect.appendChild(opt);
        });
    }

    async function loadCapabilities() {
        try {
            const resp = await apiFetch("/api/ai/status", { method: "GET" });
            if (!resp.ok) return;
            const data = await resp.json();
            const ai = data.ai || {};

            if (Array.isArray(ai.stt_languages) && ai.stt_languages.length) {
                state.sttLanguages = ai.stt_languages;
                const sttSelect = document.getElementById("vsSttLanguage");
                if (sttSelect) {
                    sttSelect.textContent = "";
                    const preferredOrder = ["unknown", "te-IN", "en-IN", "hi-IN", "ta-IN", "kn-IN", "ml-IN"];
                    const finalList = preferredOrder
                        .filter(function (code) { return state.sttLanguages.includes(code); })
                        .concat(state.sttLanguages.filter(function (code) { return !preferredOrder.includes(code); }));
                    finalList.forEach(function (code) {
                        const opt = createEl(
                            "option",
                            "",
                            code === "unknown" ? "Auto-Detect (Code-Mix)" : code
                        );
                        opt.value = code;
                        sttSelect.appendChild(opt);
                    });
                }
            }

            if (Array.isArray(ai.tts_languages) && ai.tts_languages.length) {
                state.ttsLanguages = ai.tts_languages;
                const ttsSelect = document.getElementById("vsTtsLanguage");
                if (ttsSelect) {
                    ttsSelect.textContent = "";
                    state.ttsLanguages.forEach(function (code) {
                        const opt = createEl("option", "", code);
                        opt.value = code;
                        if (code === "en-IN") opt.selected = true;
                        ttsSelect.appendChild(opt);
                    });
                }
            }

            state.recommendedSpeakers = ai.recommended_speakers || {};
            state.defaultSpeaker = ai.default_tts_speaker || "";
            const ttsSelect = document.getElementById("vsTtsLanguage");
            populateSpeakerOptions(ttsSelect ? ttsSelect.value : "en-IN");
        } catch (_err) {
            // Keep safe defaults
        }
    }

    async function loadAvailableTopics() {
        const select = document.getElementById("vsTopicSelect");
        if (!select) return;
        try {
            const resp = await apiFetch("/api/progress", { method: "GET" });
            if (!resp.ok) return;
            const data = await resp.json();
            const progress = data.progress || {};
            const roadmaps = progress.roadmaps || [];

            const collected = [];
            for (let i = 0; i < roadmaps.length; i += 1) {
                const rmResp = await apiFetch(`/api/roadmaps/${roadmaps[i].id}`, { method: "GET" });
                if (!rmResp.ok) continue;
                const rmData = await rmResp.json();
                const modules = (rmData.roadmap && rmData.roadmap.modules) || [];
                modules.forEach(function (mod) {
                    (mod.topics || []).forEach(function (t) {
                        collected.push({
                            id: t.id,
                            title: t.title,
                            moduleTitle: mod.title,
                        });
                    });
                });
            }

            state.topics = collected;
            select.textContent = "";
            const placeholder = createEl(
                "option",
                "",
                collected.length ? "Select a topic to practice..." : "Generate a roadmap first to load topics"
            );
            placeholder.value = "";
            select.appendChild(placeholder);
            collected.forEach(function (t) {
                const opt = createEl("option", "", `${t.moduleTitle} — ${t.title}`);
                opt.value = String(t.id);
                select.appendChild(opt);
            });
        } catch (_err) {
            // non-fatal
        }
    }

    function renderActiveQuestion() {
        const preview = document.getElementById("vsQuestionPreview");
        const textEl = document.getElementById("vsQuestionText");
        const conceptsEl = document.getElementById("vsQuestionConcepts");
        if (!preview || !textEl || !conceptsEl) return;

        conceptsEl.textContent = "";
        const qs = (state.activeAssessment && state.activeAssessment.questions) || [];
        const q = qs[state.activeQuestionIndex];
        if (!q) {
            preview.classList.add("is-hidden");
            return;
        }
        textEl.textContent = q.question;
        (q.expected_concepts || []).forEach(function (c) {
            conceptsEl.appendChild(createEl("span", "tag tag-teal", c));
        });
        preview.classList.remove("is-hidden");
    }

    async function loadTopicQuestions(topicId) {
        const qSelect = document.getElementById("vsQuestionSelect");
        if (!qSelect) return;
        qSelect.textContent = "";
        state.activeAssessment = null;
        state.activeQuestionIndex = 0;

        if (!topicId) {
            const opt = createEl("option", "", "Select a topic first...");
            opt.value = "";
            qSelect.appendChild(opt);
            renderActiveQuestion();
            return;
        }

        const resp = await apiFetch(`/api/learning/topics/${topicId}`, { method: "GET" });
        if (!resp.ok) {
            showBanner("error", "Could not load questions for this topic.");
            return;
        }
        const data = await resp.json();
        const assessments = (data.topic && data.topic.assessments) || [];
        if (!assessments.length || !assessments[0].questions || !assessments[0].questions.length) {
            const opt = createEl("option", "", "No questions yet — click Load Question");
            opt.value = "";
            qSelect.appendChild(opt);
            renderActiveQuestion();
            return;
        }

        state.activeAssessment = assessments[0];
        state.activeAssessment.questions.forEach(function (q, idx) {
            const opt = createEl("option", "", `Q${idx + 1}: ${q.question.slice(0, 70)}`);
            opt.value = String(idx);
            qSelect.appendChild(opt);
        });
        renderActiveQuestion();
    }

    /* ----------------------------------------------------------------------
       Microphone recording via MediaRecorder
       ---------------------------------------------------------------------- */
    function stopMediaTracks() {
        if (state.mediaStream) {
            state.mediaStream.getTracks().forEach(function (track) {
                track.stop();
            });
            state.mediaStream = null;
        }
    }

    function clearTimer() {
        if (state.timerHandle) {
            clearInterval(state.timerHandle);
            state.timerHandle = null;
        }
    }

    function setRecordingUi(recording) {
        const stage = document.getElementById("vsRecorderStage");
        const recBtn = document.getElementById("vsRecordBtn");
        const stopBtn = document.getElementById("vsStopBtn");
        const hint = document.getElementById("vsRecorderHint");
        if (stage) stage.classList.toggle("is-recording", recording);
        if (recBtn) {
            recBtn.disabled = recording || state.isBusy;
            recBtn.setAttribute("aria-label", recording ? "Recording in progress" : "Start microphone recording");
        }
        if (stopBtn) stopBtn.classList.toggle("is-hidden", !recording);
        if (hint && recording) {
            hint.textContent = "Listening... Click Stop Recording when you finish your answer.";
        }
    }

    async function transcribeRecordedBlob(blob, mimeInfo) {
        const transcriptArea = document.getElementById("vsTranscript");
        const langChip = document.getElementById("vsDetectedLang");
        const sttSelect = document.getElementById("vsSttLanguage");
        const hint = document.getElementById("vsRecorderHint");

        if (!blob || blob.size === 0) {
            showBanner("error", "Recording was empty. Please speak into the microphone and try again.");
            setVoiceState("Ready", "ready");
            return;
        }

        state.isBusy = true;
        setVoiceState("Transcribing", "busy");
        if (hint) hint.textContent = "Uploading audio securely for Saaras v4 transcription...";

        try {
            const formData = new FormData();
            const fileName = `voice_answer.${mimeInfo.ext}`;
            const typedBlob = new Blob([blob], { type: mimeInfo.uploadMime });
            formData.append("audio", typedBlob, fileName);
            const selectedStt = mapToSttLanguage(sttSelect ? sttSelect.value : "unknown", state.sttLanguages);
            formData.append("language_code", selectedStt);
            formData.append("mode", "codemix");

            const resp = await apiFetch("/api/ai/transcribe", {
                method: "POST",
                body: formData,
            });
            const data = await resp.json().catch(function () { return {}; });
            if (!resp.ok) {
                showBanner("error", data.message || "Transcription failed. Please try again.");
                setVoiceState("Error", "ready");
                return;
            }

            const tr = data.transcription || {};
            if (transcriptArea) {
                transcriptArea.value = tr.transcript || "";
                transcriptArea.focus();
            }
            if (langChip) {
                langChip.textContent = tr.language_code ? `Detected: ${tr.language_code} · ${tr.mode || "codemix"}` : "";
                langChip.classList.toggle("is-hidden", !tr.language_code);
            }
            if (!tr.transcript) {
                showBanner("error", "No speech was detected in the recording. Please try speaking clearly.");
            } else {
                showBanner("success", "Transcription complete! Review or edit your answer before submitting.");
            }
            if (hint) hint.textContent = "Review your transcript below and click Submit Answer for Evaluation.";
            setVoiceState("Transcribed", "done");
        } catch (_err) {
            showBanner("error", "Network error while transcribing audio.");
            setVoiceState("Error", "ready");
        } finally {
            state.isBusy = false;
            setRecordingUi(false);
        }
    }

    async function startRecording() {
        if (state.isBusy || (state.mediaRecorder && state.mediaRecorder.state === "recording")) {
            return;
        }
        showBanner("", "");

        if (!navigator.mediaDevices || typeof navigator.mediaDevices.getUserMedia !== "function") {
            showBanner("error", "Your browser does not support microphone recording. Try Chrome, Edge, or Firefox on HTTPS/localhost.");
            return;
        }

        const supportedMime = selectSupportedMimeType();
        if (!supportedMime) {
            showBanner("error", "No compatible audio recording format is supported by this browser.");
            return;
        }

        try {
            const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
            state.mediaStream = stream;
            state.audioChunks = [];
            state.recordingMime = supportedMime;

            const recorderOptions = MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(supportedMime.mimeType)
                ? { mimeType: supportedMime.mimeType }
                : undefined;
            const recorder = new MediaRecorder(stream, recorderOptions);
            state.mediaRecorder = recorder;

            recorder.addEventListener("dataavailable", function (ev) {
                if (ev.data && ev.data.size > 0) {
                    state.audioChunks.push(ev.data);
                }
            });

            recorder.addEventListener("stop", function () {
                clearTimer();
                stopMediaTracks();
                const blob = new Blob(state.audioChunks, { type: supportedMime.uploadMime });
                state.audioChunks = [];
                setRecordingUi(false);
                transcribeRecordedBlob(blob, supportedMime);
            });

            recorder.addEventListener("error", function () {
                clearTimer();
                stopMediaTracks();
                setRecordingUi(false);
                showBanner("error", "An error occurred while recording audio.");
                setVoiceState("Error", "ready");
            });

            recorder.start();
            state.startedAt = Date.now();
            document.getElementById("vsTimer").textContent = "00:00";
            state.timerHandle = setInterval(function () {
                const elapsed = (Date.now() - state.startedAt) / 1000;
                document.getElementById("vsTimer").textContent = formatDuration(elapsed);
            }, 250);

            setRecordingUi(true);
            setVoiceState("Recording", "recording");
        } catch (err) {
            stopMediaTracks();
            if (err && (err.name === "NotAllowedError" || err.name === "PermissionDeniedError")) {
                showBanner("error", "Microphone permission was denied. Allow microphone access in your browser settings and try again.");
            } else if (err && (err.name === "NotFoundError" || err.name === "DevicesNotFoundError")) {
                showBanner("error", "No microphone device was detected.");
            } else {
                showBanner("error", "Could not access the microphone. Check browser permissions and device availability.");
            }
            setVoiceState("Ready", "ready");
        }
    }

    function stopRecording() {
        if (state.mediaRecorder && state.mediaRecorder.state === "recording") {
            state.mediaRecorder.stop();
        }
    }

    /* ----------------------------------------------------------------------
       Voice Evaluation Display
       ---------------------------------------------------------------------- */
    function renderEvaluationCard(result) {
        const box = document.getElementById("vsEvalBox");
        const content = document.getElementById("vsEvalContent");
        if (!box || !content) return;
        content.textContent = "";

        const scoreGrid = createEl("div", "ai-score-grid");
        [
            { label: "Overall", value: `${result.overall_score}/100`, overall: true },
            { label: "Correctness", value: `${result.correctness_score}` },
            { label: "Coverage", value: `${result.concept_coverage_score}` },
            { label: "Accuracy", value: `${result.technical_accuracy_score}` },
            { label: "Clarity", value: `${result.clarity_score}` },
        ].forEach(function (entry) {
            const tile = createEl("div", entry.overall ? "ai-score-box is-overall" : "ai-score-box");
            tile.appendChild(createEl("strong", "", entry.value));
            tile.appendChild(createEl("span", "", entry.label));
            scoreGrid.appendChild(tile);
        });
        content.appendChild(scoreGrid);

        if (result.missing_concepts && result.missing_concepts.length) {
            const b = createEl("div", "ai-block");
            b.appendChild(createEl("h4", "", "Missing Concepts"));
            const chips = createEl("div", "ai-chip-list");
            result.missing_concepts.forEach(function (c) {
                chips.appendChild(createEl("span", "tag", c));
            });
            b.appendChild(chips);
            content.appendChild(b);
        }

        if (result.improvement_suggestions && result.improvement_suggestions.length) {
            const b = createEl("div", "ai-block");
            b.appendChild(createEl("h4", "", "Improvement Suggestions"));
            const ul = createEl("ul", "ai-bullet-list");
            result.improvement_suggestions.forEach(function (s) {
                ul.appendChild(createEl("li", "", s));
            });
            b.appendChild(ul);
            content.appendChild(b);
        }

        if (result.feedback_text) {
            const b = createEl("div", "ai-block");
            b.appendChild(createEl("h4", "", "Feedback Summary"));
            b.appendChild(createEl("p", "", result.feedback_text));
            content.appendChild(b);
        }

        box.classList.remove("is-hidden");
    }

    async function submitVoiceAnswer() {
        const submitBtn = document.getElementById("vsSubmitAnswerBtn");
        const transcript = (document.getElementById("vsTranscript").value || "").trim();

        if (!state.activeTopicId) {
            showBanner("error", "Select a learning topic first.");
            return;
        }
        if (!state.activeAssessment) {
            showBanner("error", "Load or generate a practice question for this topic first.");
            return;
        }
        if (!transcript) {
            showBanner("error", "Record or enter an answer before submitting.");
            return;
        }
        if (state.isBusy) return;

        showBanner("", "");
        state.isBusy = true;
        setBtnLoading(submitBtn, true, "Evaluating...", "Submit Answer for Evaluation");
        setVoiceState("Evaluating", "busy");
        try {
            const ttsLang = document.getElementById("vsTtsLanguage").value || "en-IN";
            const resp = await apiFetch(`/api/learning/topics/${state.activeTopicId}/evaluate`, {
                method: "POST",
                body: JSON.stringify({
                    assessment_id: state.activeAssessment.id,
                    question_index: state.activeQuestionIndex,
                    student_answer: transcript,
                    language: ttsLang,
                    include_feedback: true,
                }),
            });
            const data = await resp.json().catch(function () { return {}; });
            if (resp.status === 401) {
                showBanner("error", "Your session has expired. Redirecting to sign in...");
                window.setTimeout(function () { window.location.href = "/login"; }, 400);
                return;
            }
            if (!resp.ok) {
                showBanner("error", data.message || "Could not evaluate your answer.");
                setVoiceState("Error", "ready");
                return;
            }
            state.lastEvaluation = data.result;
            renderEvaluationCard(state.lastEvaluation);
            document.dispatchEvent(
                new CustomEvent("skillforge:evaluation-saved", {
                    detail: { topicId: state.activeTopicId, result: state.lastEvaluation },
                })
            );
            showBanner("success", `Evaluated! Score: ${state.lastEvaluation.overall_score}/100. Click Listen to Feedback to hear it.`);
            setVoiceState("Evaluated", "done");
        } catch (_err) {
            showBanner("error", "Network error while evaluating your answer.");
            setVoiceState("Error", "ready");
        } finally {
            state.isBusy = false;
            setBtnLoading(submitBtn, false, "Evaluating...", "Submit Answer for Evaluation");
        }
    }

    /* ----------------------------------------------------------------------
       Event Wiring
       ---------------------------------------------------------------------- */
    function initVoiceStudio() {
        if (!document.getElementById("voice-studio")) return;

        loadCapabilities();
        loadAvailableTopics();
        setVoiceState("Ready", "ready");

        const ttsSelect = document.getElementById("vsTtsLanguage");
        if (ttsSelect) {
            ttsSelect.addEventListener("change", function () {
                populateSpeakerOptions(ttsSelect.value);
            });
        }

        const topicSelect = document.getElementById("vsTopicSelect");
        if (topicSelect) {
            topicSelect.addEventListener("change", function () {
                state.activeTopicId = topicSelect.value ? Number.parseInt(topicSelect.value, 10) : null;
                loadTopicQuestions(state.activeTopicId);
            });
        }

        const qSelect = document.getElementById("vsQuestionSelect");
        if (qSelect) {
            qSelect.addEventListener("change", function () {
                state.activeQuestionIndex = Number.parseInt(qSelect.value, 10) || 0;
                renderActiveQuestion();
            });
        }

        const syncBtn = document.getElementById("vsSyncBtn");
        if (syncBtn) {
            syncBtn.addEventListener("click", function () {
                loadAvailableTopics();
                loadCapabilities();
            });
        }

        const loadQBtn = document.getElementById("vsLoadQuestionBtn");
        if (loadQBtn) {
            loadQBtn.addEventListener("click", async function () {
                if (!state.activeTopicId) {
                    showBanner("error", "Choose a learning topic before loading a question.");
                    return;
                }
                loadQBtn.disabled = true;
                loadQBtn.textContent = "Generating...";
                try {
                    const resp = await apiFetch(`/api/learning/topics/${state.activeTopicId}/questions`, {
                        method: "POST",
                        body: JSON.stringify({ difficulty: "medium", count: 2 }),
                    });
                    const data = await resp.json().catch(function () { return {}; });
                    if (resp.status === 401) {
                        showBanner("error", "Your session has expired. Redirecting to sign in...");
                        window.setTimeout(function () { window.location.href = "/login"; }, 400);
                        return;
                    }
                    if (!resp.ok) {
                        showBanner("error", data.message || "Could not generate question.");
                        return;
                    }
                    state.activeAssessment = data.assessment;
                    state.activeQuestionIndex = 0;
                    const qEl = document.getElementById("vsQuestionSelect");
                    qEl.textContent = "";
                    state.activeAssessment.questions.forEach(function (q, idx) {
                        const opt = createEl("option", "", `Q${idx + 1}: ${q.question.slice(0, 70)}`);
                        opt.value = String(idx);
                        qEl.appendChild(opt);
                    });
                    renderActiveQuestion();
                    showBanner("success", "Practice question ready! Click the microphone to answer.");
                } catch (_err) {
                    showBanner("error", "Network error while generating a practice question. Please try again.");
                } finally {
                    loadQBtn.disabled = false;
                    loadQBtn.textContent = "Load Question";
                }
            });
        }

        document.getElementById("vsRecordBtn").addEventListener("click", startRecording);
        document.getElementById("vsStopBtn").addEventListener("click", stopRecording);
        document.getElementById("vsSubmitAnswerBtn").addEventListener("click", submitVoiceAnswer);
        document.getElementById("vsClearTranscriptBtn").addEventListener("click", function () {
            document.getElementById("vsTranscript").value = "";
            document.getElementById("vsDetectedLang").classList.add("is-hidden");
        });

        const listenFeedbackBtn = document.getElementById("vsListenFeedbackBtn");
        if (listenFeedbackBtn) {
            listenFeedbackBtn.addEventListener("click", function () {
                if (!state.lastEvaluation) {
                    showBanner("error", "Submit an answer first to hear spoken feedback.");
                    return;
                }
                const spoken = buildSpokenFeedbackText(state.lastEvaluation);
                speakText(
                    spoken,
                    document.getElementById("vsTtsLanguage").value,
                    "Evaluation Feedback",
                    listenFeedbackBtn,
                    "Listen to Feedback"
                );
            });
        }

        // Connect TTS to Phase 3 Grounded Learning Explanation
        const listenExpBtn = document.getElementById("leListenExplanationBtn");
        const stopExpBtn = document.getElementById("leStopExplanationBtn");
        document.addEventListener("skillforge:explanation-ready", function (ev) {
            const detail = ev.detail || {};
            state.lastExplanation = detail.explanation || null;
            state.lastExplanationLang = detail.language || "en-IN";
            if (listenExpBtn && state.lastExplanation) {
                listenExpBtn.classList.remove("is-hidden");
            }
        });
        if (listenExpBtn) {
            listenExpBtn.addEventListener("click", function () {
                const spoken = buildSpokenExplanationText(state.lastExplanation);
                speakText(
                    spoken,
                    state.lastExplanationLang,
                    "Learning Explanation",
                    listenExpBtn,
                    "Listen to Explanation"
                );
            });
        }
        if (stopExpBtn) {
            stopExpBtn.addEventListener("click", function () {
                const audio = document.getElementById("vsAudioElement");
                if (audio) {
                    audio.pause();
                    audio.currentTime = 0;
                    updateAudioControls("Stopped", "Play");
                }
                stopExpBtn.classList.add("is-hidden");
            });
        }

        // Shared audio playback controls
        const audioEl = document.getElementById("vsAudioElement");
        const playPauseBtn = document.getElementById("vsPlayPauseBtn");
        const replayBtn = document.getElementById("vsReplayBtn");
        const stopAudioBtn = document.getElementById("vsStopAudioBtn");

        if (audioEl) {
            audioEl.addEventListener("ended", function () {
                updateAudioControls("Playback finished", "Play");
                if (stopExpBtn) stopExpBtn.classList.add("is-hidden");
            });
            audioEl.addEventListener("pause", function () {
                if (audioEl.currentTime > 0 && !audioEl.ended) {
                    updateAudioControls("Paused", "Play");
                }
            });
            audioEl.addEventListener("play", function () {
                updateAudioControls("Playing...", "Pause");
                if (stopExpBtn && state.lastExplanation) stopExpBtn.classList.remove("is-hidden");
            });
        }
        if (playPauseBtn && audioEl) {
            playPauseBtn.addEventListener("click", function () {
                if (!state.currentBlobUrl) return;
                if (audioEl.paused) {
                    audioEl.play().catch(function () {});
                } else {
                    audioEl.pause();
                }
            });
        }
        if (replayBtn && audioEl) {
            replayBtn.addEventListener("click", function () {
                if (!state.currentBlobUrl) return;
                audioEl.currentTime = 0;
                audioEl.play().catch(function () {});
            });
        }
        if (stopAudioBtn && audioEl) {
            stopAudioBtn.addEventListener("click", function () {
                audioEl.pause();
                audioEl.currentTime = 0;
                updateAudioControls("Stopped", "Play");
                if (stopExpBtn) stopExpBtn.classList.add("is-hidden");
            });
        }

        window.addEventListener("beforeunload", function () {
            clearTimer();
            stopMediaTracks();
            releaseAudioUrl();
        });
    }

    document.addEventListener("DOMContentLoaded", initVoiceStudio);
})();
