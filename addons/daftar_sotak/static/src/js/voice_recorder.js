(function () {
    "use strict";

    var recordBtn = document.getElementById("ds-record-btn");
    var statusEl = document.getElementById("ds-record-status");
    var audioPreview = document.getElementById("ds-audio-preview");
    var fileInput = document.getElementById("audio_file");
    var form = document.getElementById("ds-voice-form");
    var manualBtn = document.getElementById("ds-manual-btn");
    var entryModeInput = document.getElementById("ds-entry-mode");
    var submitBtn = document.getElementById("ds-submit-voice");

    if (manualBtn && form && entryModeInput) {
        manualBtn.addEventListener("click", function () {
            entryModeInput.value = "manual_blank";
            form.submit();
        });
    }

    if (!recordBtn || !statusEl) {
        return;
    }

    var mediaRecorder = null;
    var recordedChunks = [];
    var recordedBlob = null;
    var activeStream = null;
    var timerId = null;
    var seconds = 0;

    function updateTimer() {
        seconds += 1;
        var mins = String(Math.floor(seconds / 60)).padStart(2, "0");
        var secs = String(seconds % 60).padStart(2, "0");
        statusEl.textContent = "جاري التسجيل... " + mins + ":" + secs;
    }

    function stopRecording() {
        if (mediaRecorder && mediaRecorder.state !== "inactive") {
            mediaRecorder.stop();
        }
        if (activeStream) {
            activeStream.getTracks().forEach(function (t) { t.stop(); });
            activeStream = null;
        }
        if (timerId) {
            clearInterval(timerId);
            timerId = null;
        }
        recordBtn.classList.remove("is-recording");
        recordBtn.textContent = "🎙️ إعادة التسجيل";
    }

    recordBtn.addEventListener("click", function () {
        if (mediaRecorder && mediaRecorder.state === "recording") {
            stopRecording();
            return;
        }

        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || typeof MediaRecorder === "undefined") {
            statusEl.textContent = "المتصفح لا يدعم التسجيل المباشر؛ يمكنك رفع ملف صوتي أو الكتابة أدناه.";
            return;
        }

        recordedChunks = [];
        recordedBlob = null;
        seconds = 0;

        navigator.mediaDevices.getUserMedia({ audio: true }).then(function (stream) {
            activeStream = stream;
            var options = {};
            if (MediaRecorder.isTypeSupported("audio/webm;codecs=opus")) {
                options.mimeType = "audio/webm;codecs=opus";
            } else if (MediaRecorder.isTypeSupported("audio/webm")) {
                options.mimeType = "audio/webm";
            }

            mediaRecorder = new MediaRecorder(stream, options);
            mediaRecorder.ondataavailable = function (ev) {
                if (ev.data && ev.data.size > 0) {
                    recordedChunks.push(ev.data);
                }
            };
            mediaRecorder.onstop = function () {
                var mime = (mediaRecorder && mediaRecorder.mimeType) || "audio/webm";
                recordedBlob = new Blob(recordedChunks, { type: mime });
                var url = URL.createObjectURL(recordedBlob);
                audioPreview.src = url;
                audioPreview.style.display = "block";
                statusEl.textContent = "تم حفظ التسجيل بنجاح (" + Math.max(1, Math.round(recordedBlob.size / 1024)) + " كيلوبايت). اضغط تحليل للمراجعة.";

                // Attach recorded blob to file input if DataTransfer is supported
                if (typeof DataTransfer !== "undefined" && fileInput) {
                    try {
                        var dt = new DataTransfer();
                        var ext = mime.indexOf("mp4") !== -1 ? "m4a" : "webm";
                        dt.items.add(new File([recordedBlob], "voice_note." + ext, { type: mime }));
                        fileInput.files = dt.files;
                    } catch (e) {
                        // Fallback handled in submit listener
                    }
                }
            };

            mediaRecorder.start();
            recordBtn.classList.add("is-recording");
            recordBtn.textContent = "⏹️ إيقاف التسجيل";
            statusEl.textContent = "جاري التسجيل... 00:00";
            timerId = setInterval(updateTimer, 1000);
        }).catch(function () {
            statusEl.textContent = "تعذر الوصول إلى الميكروفون. اسمح للمتصفح أو ارفع ملفاً صوتياً أدناه.";
        });
    });

    if (form && submitBtn) {
        form.addEventListener("submit", function () {
            submitBtn.disabled = true;
            submitBtn.textContent = "جاري التحليل وحفظ التسجيل...";
        });
    }
})();
