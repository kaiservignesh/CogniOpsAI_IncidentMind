
import { useEffect, useRef, useState } from "react";
import {
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  Paper,
  Stack,
  TextField,
  Typography,
} from "@mui/material";

interface Transcript {
  role: "user" | "assistant";
  text: string;
}

const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

const WS_URL =
  API_BASE_URL.replace(/^http/, "ws") + "/api/incidentmind/voice";

export default function IncidentMindVoice() {
  const [status, setStatus] = useState("Disconnected");
  const [transcripts, setTranscripts] = useState<Transcript[]>([]);
  const [error, setError] = useState("");
  const [connecting, setConnecting] = useState(false);
  const [textCommand, setTextCommand] = useState("");
  const [speaking, setSpeaking] = useState(false);

  const socketRef = useRef<WebSocket | null>(null);
  const audioContextRef = useRef<AudioContext | null>(null);
  const microphoneStreamRef = useRef<MediaStream | null>(null);
  const processorRef = useRef<ScriptProcessorNode | null>(null);
  const sourceRef = useRef<MediaStreamAudioSourceNode | null>(null);
  const nextPlaybackTimeRef = useRef(0);

  const addTranscript = (role: "user" | "assistant", text: string) => {
    setTranscripts((previous) => [...previous, { role, text }]);
  };

  // Browser text-to-speech for generated IncidentMind answers.
  const speakText = (text: string) => {
    if (!("speechSynthesis" in window)) {
      setError("Speech playback is not supported by this browser.");
      return;
    }

    window.speechSynthesis.cancel();

    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = "en-IN";
    utterance.rate = 1;
    utterance.pitch = 1;

    utterance.onstart = () => setSpeaking(true);
    utterance.onend = () => setSpeaking(false);
    utterance.onerror = () => setSpeaking(false);

    window.speechSynthesis.speak(utterance);
  };

  const stopSpeaking = () => {
    if ("speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }

    setSpeaking(false);
  };

  const stopMicrophone = () => {
    processorRef.current?.disconnect();
    sourceRef.current?.disconnect();

    microphoneStreamRef.current?.getTracks().forEach((track) => {
      track.stop();
    });

    processorRef.current = null;
    sourceRef.current = null;
    microphoneStreamRef.current = null;
  };

  const playAudio = async (base64Audio: string) => {
    const context = audioContextRef.current;

    if (!context) return;

    if (context.state === "suspended") {
      await context.resume();
    }

    const binary = atob(base64Audio);
    const pcm = new Int16Array(binary.length / 2);

    for (let i = 0; i < pcm.length; i++) {
      const low = binary.charCodeAt(i * 2);
      const high = binary.charCodeAt(i * 2 + 1);
      let sample = (high << 8) | low;

      if (sample >= 32768) sample -= 65536;

      pcm[i] = sample;
    }

    const audioBuffer = context.createBuffer(
      1,
      pcm.length,
      24000,
    );

    const channel = audioBuffer.getChannelData(0);

    for (let i = 0; i < pcm.length; i++) {
      channel[i] = pcm[i] / 32768;
    }

    const source = context.createBufferSource();
    source.buffer = audioBuffer;
    source.connect(context.destination);

    const startTime = Math.max(
      context.currentTime,
      nextPlaybackTimeRef.current,
    );

    source.start(startTime);
    nextPlaybackTimeRef.current = startTime + audioBuffer.duration;
  };

  const disconnect = () => {
    stopSpeaking();
    stopMicrophone();

    if (socketRef.current) {
      if (socketRef.current.readyState === WebSocket.OPEN) {
        socketRef.current.send(JSON.stringify({ type: "end" }));
        socketRef.current.close();
      }

      socketRef.current = null;
    }

    if (audioContextRef.current) {
      void audioContextRef.current.close();
      audioContextRef.current = null;
    }

    setStatus("Disconnected");
    setConnecting(false);
  };

  const connect = async () => {
    setError("");
    setConnecting(true);

    try {
      const token = localStorage.getItem("access_token");

      if (!token) {
        throw new Error("Please log in again.");
      }

      const audioContext = new AudioContext({
        sampleRate: 16000,
      });

      audioContextRef.current = audioContext;
      nextPlaybackTimeRef.current = 0;

      const socket = new WebSocket(WS_URL);
      socketRef.current = socket;

      socket.onopen = () => {
        socket.send(
          JSON.stringify({
            type: "auth",
            token,
          }),
        );
      };

      socket.onmessage = async (event) => {
        const message = JSON.parse(event.data);

        if (message.type === "connected") {
          setStatus("Connected");
          setConnecting(false);
          return;
        }

        if (message.type === "transcript") {
          if (message.text) {
            const role =
              message.role === "user" ? "user" : "assistant";

            addTranscript(role, message.text);

            // Only speak messages explicitly marked by the backend.
            if (role === "assistant" && message.speak === true) {
              speakText(message.text);
            }
          }

          return;
        }

        if (message.type === "audio") {
          await playAudio(message.data);
          return;
        }

        if (message.type === "error") {
          setError(message.message);
        }
      };

      socket.onerror = () => {
        setError("WebSocket connection failed.");
        setConnecting(false);
      };

      socket.onclose = () => {
        stopMicrophone();
        setStatus("Disconnected");
        setConnecting(false);
      };
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Connection failed.",
      );
      setConnecting(false);
    }
  };

  const startMicrophone = async () => {
    try {
      const socket = socketRef.current;
      const context = audioContextRef.current;

      if (!socket || socket.readyState !== WebSocket.OPEN || !context) {
        throw new Error("Connect to IncidentMind first.");
      }

      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
        },
      });

      microphoneStreamRef.current = stream;

      const source = context.createMediaStreamSource(stream);
      const processor = context.createScriptProcessor(4096, 1, 1);

      sourceRef.current = source;
      processorRef.current = processor;

      processor.onaudioprocess = (event) => {
        if (socket.readyState !== WebSocket.OPEN) return;

        const input = event.inputBuffer.getChannelData(0);
        const pcm = new Int16Array(input.length);

        for (let i = 0; i < input.length; i++) {
          const sample = Math.max(-1, Math.min(1, input[i]));

          pcm[i] = sample < 0
            ? sample * 32768
            : sample * 32767;
        }

        const bytes = new Uint8Array(pcm.buffer);
        let binary = "";

        for (let i = 0; i < bytes.length; i++) {
          binary += String.fromCharCode(bytes[i]);
        }

        socket.send(
          JSON.stringify({
            type: "audio",
            data: btoa(binary),
          }),
        );
      };

      source.connect(processor);
      processor.connect(context.destination);

      setStatus("Listening");
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Microphone could not be started.",
      );
    }
  };

  const sendTextCommand = () => {
    const socket = socketRef.current;
    const command = textCommand.trim();

    if (!command || !socket || socket.readyState !== WebSocket.OPEN) {
      return;
    }

    socket.send(
      JSON.stringify({
        type: "text",
        text: command,
      }),
    );

    addTranscript("user", command);
    setTextCommand("");
  };

  useEffect(() => {
    return () => {
      stopMicrophone();
      stopSpeaking();

      if (socketRef.current?.readyState === WebSocket.OPEN) {
        socketRef.current.close();
      }

      if (audioContextRef.current) {
        void audioContextRef.current.close();
      }
    };
  }, []);

  return (
    <Box sx={{ p: 3 }}>
      <Typography variant="h4" fontWeight={700} gutterBottom>
        IncidentMind Voice Assistant
      </Typography>

      <Typography color="text.secondary" sx={{ mb: 3 }}>
        Talk to your AI-powered IT operations assistant.
      </Typography>

      <Paper sx={{ p: 3, mb: 3 }}>
        <Stack
          direction="row"
          alignItems="center"
          spacing={2}
          flexWrap="wrap"
          useFlexGap
        >
          <Chip
            label={status}
            color={
              status === "Listening" || status === "Connected"
                ? "success"
                : "default"
            }
          />

          <Button
            variant="contained"
            onClick={connect}
            disabled={connecting || status !== "Disconnected"}
          >
            {connecting ? (
              <CircularProgress size={20} color="inherit" />
            ) : (
              "Connect to Gemini"
            )}
          </Button>

          <Button
            variant="outlined"
            color="error"
            onClick={disconnect}
            disabled={status === "Disconnected" && !connecting}
          >
            Disconnect
          </Button>

          <Button
            variant="contained"
            color="success"
            onClick={startMicrophone}
            disabled={status !== "Connected"}
          >
            Start Microphone
          </Button>

          <Button
            variant="outlined"
            onClick={stopMicrophone}
            disabled={status !== "Listening"}
          >
            Stop Microphone
          </Button>

          <Button
            variant="outlined"
            color="warning"
            onClick={stopSpeaking}
            disabled={!speaking}
          >
            Stop Speaking
          </Button>
        </Stack>

        {error && (
          <Alert severity="error" sx={{ mt: 2 }}>
            {error}
          </Alert>
        )}
      </Paper>

      <Paper sx={{ p: 3, minHeight: 300, mb: 3 }}>
        <Typography variant="h6" gutterBottom>
          Conversation
        </Typography>

        {transcripts.length === 0 ? (
          <Typography color="text.secondary">
            Your conversation will appear here.
          </Typography>
        ) : (
          <Stack spacing={2}>
            {transcripts.map((item, index) => (
              <Box
                key={index}
                sx={{
                  p: 2,
                  borderRadius: 2,
                  bgcolor:
                    item.role === "user"
                      ? "action.selected"
                      : "background.default",
                }}
              >
                <Typography variant="caption" fontWeight={700}>
                  {item.role === "user" ? "YOU" : "INCIDENTMIND"}
                </Typography>

                <Typography sx={{ whiteSpace: "pre-wrap" }}>
                  {item.text}
                </Typography>
              </Box>
            ))}
          </Stack>
        )}
      </Paper>

      <Paper sx={{ p: 3 }}>
        <Typography variant="h6" gutterBottom>
          Text command (testing)
        </Typography>

        <Stack direction="row" spacing={2}>
          <TextField
            fullWidth
            size="small"
            placeholder="Ask IncidentMind a question..."
            value={textCommand}
            onChange={(event) => setTextCommand(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") sendTextCommand();
            }}
          />

          <Button
            variant="contained"
            onClick={sendTextCommand}
            disabled={status !== "Connected" || !textCommand.trim()}
          >
            Send
          </Button>
        </Stack>
      </Paper>
    </Box>
  );
}
