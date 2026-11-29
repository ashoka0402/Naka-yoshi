"use client";

import { useEffect, useRef, useState } from "react";
import { RoomSession, type Bubble, type FriendId, type Persona, type Snapshot, type Trace } from "@/lib/session";

const DEFAULTS: Persona[] = [
  { id: "mira", name: "Kaito", description: "Notices the little things", voice: "slt" },
  { id: "kabir", name: "Shin", description: "A little dry humour", voice: "rms" },
  { id: "anya", name: "Yuki", description: "Always one more question", voice: "awb" },
  { id: "rohan", name: "Sakura", description: "Keeps things grounded", voice: "kal" },
];

function Icon({ name }: { name: "mic" | "stop" | "leave" | "arrow" | "wave" }) {
  return <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    {name === "mic" && <><rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 10v2a7 7 0 0014 0v-2M12 19v3M8 22h8"/></>}
    {name === "stop" && <rect x="5" y="5" width="14" height="14" rx="3"/>}
    {name === "leave" && <><path d="M9 5H4v14h5M14 8l4 4-4 4M9 12h10"/></>}
    {name === "arrow" && <path d="M5 12h14M13 6l6 6-6 6"/>}
    {name === "wave" && <path d="M4 10v4M8 6v12M12 3v18M16 7v10M20 10v4"/>}
  </svg>;
}

function VoiceOrb({ active, listening, self }: { active: boolean; listening?: boolean; self?: boolean }) {
  return <div className={`voice-orb ${active ? "is-active" : ""} ${listening ? "is-listening" : ""} ${self ? "is-self" : ""}`} aria-hidden="true">
    <span className="orb-core"/><span className="orb-ring ring-one"/><span className="orb-ring ring-two"/><span className="orb-ring ring-three"/>
    <span className="orb-particles">{Array.from({ length: 14 }, (_, i) => <i key={i}/>)}</span>
  </div>;
}

export default function Home() {
  const session = useRef<RoomSession | null>(null);
  const joining = useRef(false);
  const [status, setStatus] = useState<"idle" | "joining" | "connected">("idle");
  const [roster, setRoster] = useState(DEFAULTS);
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [speaker, setSpeaker] = useState<FriendId | null>(null);
  const [muted, setMuted] = useState(false);
  const [vad, setVad] = useState(true);
  const [level, setLevel] = useState(0);
  const [text, setText] = useState("");
  const [target, setTarget] = useState<FriendId | null>(null);
  const [conversationMode, setConversationMode] = useState<"direct" | "social" | "spectator">("direct");
  const [bubbles, setBubbles] = useState<Bubble[]>([]);
  const [traces, setTraces] = useState<Trace[]>([]);
  const [error, setError] = useState("");
  const [diagnostics, setDiagnostics] = useState(false);
  const [transport, setTransport] = useState<"diagnostic" | "livekit">("diagnostic");
  const [profile, setProfile] = useState<"local_fixture" | "local_pipeline">("local_fixture");
  const [participants, setParticipants] = useState<FriendId[]>(DEFAULTS.map((p) => p.id));
  const connected = status === "connected";
  const visibleRoster = connected ? roster : DEFAULTS.filter((p) => participants.includes(p.id));

  useEffect(() => () => session.current?.leave(), []);

  async function join() {
    if (joining.current || session.current) return;
    joining.current = true;
    setStatus("joining"); setError(""); setTraces([]); setBubbles([]); setMuted(false);
    setTarget(null);
    if (participants.length === 1) setConversationMode("direct");
    const room = new RoomSession({
      snapshot: (value) => { setSnapshot(value); setRoster(value.roster); },
      level: setLevel, playback: setSpeaker,
      bubble: (value) => setBubbles((items) => {
        const at = items.findIndex((item) => item.grant === value.grant);
        return (at < 0 ? [...items, value] : items.map((item, i) => i === at ? value : item)).slice(-10);
      }),
      memoryCleared: () => { setBubbles([]); setText(""); },
      notice: setError,
      trace: (value) => setTraces((items) => [...items, value].slice(-80)),
      ended: (reason) => {
        setStatus("idle"); setSnapshot(null); session.current = null;
        if (reason) setError(reason);
      },
    }, transport, profile, participants);
    session.current = room;
    try { await room.join(); setStatus("connected"); room.setVad(vad); }
    catch (e) { setError(e instanceof Error ? e.message : "Could not join the local room."); }
    finally { joining.current = false; }
  }

  function invite(persona: Persona) {
    setTarget(persona.id);
    if (connected && profile === "local_fixture") session.current?.commit(`Hey ${persona.name}, this is a handoff test.`, persona.id);
  }

  function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!text.trim()) return;
    session.current?.commit(text.trim(), target, profile === "local_pipeline" && visibleRoster.length > 1 ? conversationMode : "direct");
    setText("");
  }

  return <main>
    <header className="topbar">
      <a className="brand" href="/" aria-label="Nakayoshi home"><span className="brand-mark"><span/></span>Nakayoshi<span className="alpha">VOICE ROOM</span></a>
      <span className="local"><span/>Local session · no paid APIs</span>
    </header>

    <section className="intro">
      <div className="eyebrow">YOUR FAVOURITE PEOPLE. ONE VIBRANT ROOM.</div>
      <h1>Say it out loud.<br/><span>Watch the room listen.</span></h1>
      <p>Every voice becomes a living orbit.<br className="desktop-break"/> Step in, interrupt, and keep the conversation moving.</p>
    </section>

    <section className="room" aria-label="Voice call room">
      <div className="room-heading"><div><span className={`connection ${connected ? "live" : ""}`}/>{connected ? "Room is live" : "Your private room"}<span className="seat-count">{visibleRoster.length + 1} seats</span></div><span className="room-mode">INTERRUPTION LAB / 01</span></div>
      <div className="seats">
        {visibleRoster.map((persona) => <button key={persona.id} type="button"
          data-testid={`seat-${persona.id}`} onClick={() => invite(persona)}
          className={`seat seat-${persona.id} ${speaker === persona.id ? "speaking" : ""} ${target === persona.id ? "selected" : ""}`}
          aria-label={`${connected ? "Invite" : "Select"} ${persona.name}`} aria-pressed={target === persona.id}>
          <div className="avatar"><VoiceOrb active={speaker === persona.id} listening={connected && speaker !== persona.id}/></div>
          <h2>{persona.name}</h2><p>{persona.description}</p>
          <div className="seat-status">{speaker === persona.id ? <><span className="tiny-wave">▂ ▆ ▃ ▇ ▂</span> Speaking</> : connected ? "Listening" : "Ready when you are"}</div>
        </button>)}
        <div className={`seat you ${level > 0.1 && !muted ? "human-active" : ""}`}>
          <div className="avatar you-avatar"><VoiceOrb active={level > 0.1 && !muted} self/><span className="you-dot"/></div>
          <h2>You</h2><p>Your seat is ready</p>
          <div className="level-meter" aria-label="Microphone level"><span style={{ width: `${muted ? 0 : level * 100}%` }}/></div>
          <div className="seat-status">{!connected ? "Take your seat" : muted ? "Mic is muted" : "Mic stays open"}</div>
        </div>
      </div>

      <div className="room-message" aria-live="polite">
        {speaker ? <><span className="pulse"/>{roster.find((p) => p.id === speaker)?.name} has the floor. Speak or press Stop to take it.</>
          : connected ? <><span className="soft-dot"/>{snapshot?.social_mode ? "Friends are taking turns. Speak or press Stop to join in." : profile === "local_pipeline" ? "You have the floor. Speak or choose a topic." : "You have the floor. Invite a friend to test a reply."}</>
          : "A little less typing. A little more being heard."}
      </div>
      {!connected && <div className="lab-actions" aria-label="Choose friends">
        <p>Choose who joins your call</p>
        {DEFAULTS.map((friend) => <label key={friend.id} className="vad-option">
          <input type="checkbox" checked={participants.includes(friend.id)}
            disabled={status === "joining" || transport === "livekit" || (participants.length === 1 && participants.includes(friend.id))}
            onChange={(e) => {
              setParticipants((old) => e.target.checked ? [...old, friend.id] : old.filter((id) => id !== friend.id));
              setTarget(null);
            }}/>
          <span>{friend.name}</span>
        </label>)}
      </div>}
      <div className="controls">
        {!connected && <select className="transport-select" aria-label="Inference profile"
          value={profile} disabled={status === "joining"}
          onChange={(e) => {
            const value = e.target.value as "local_fixture" | "local_pipeline";
            setProfile(value);
            if (value === "local_pipeline") setTransport("diagnostic");
          }}>
          <option value="local_fixture">Offline test voices</option>
          <option value="local_pipeline">Local AI conversation</option>
        </select>}
        {!connected && <select className="transport-select" aria-label="Audio transport"
          value={transport} disabled={status === "joining"}
          onChange={(e) => {
            const value = e.target.value as "diagnostic" | "livekit";
            setTransport(value);
            if (value === "livekit") setParticipants(DEFAULTS.map((p) => p.id));
          }}>
          <option value="diagnostic">Diagnostic audio</option><option value="livekit" disabled={profile === "local_pipeline"}>WebRTC · local LiveKit</option>
        </select>}
        {!connected ? <button className="join primary" onClick={join} disabled={status === "joining"}>
          <Icon name="mic"/>{status === "joining" ? "Opening your room…" : "Join the room"}<Icon name="arrow"/></button>
          : <><button className={`control ${muted ? "muted" : ""}`} onClick={() => { const value = !muted; setMuted(value); session.current?.setMuted(value); }} aria-pressed={muted}><Icon name="mic"/>{muted ? "Unmute" : "Mute mic"}</button>
            <button className="control stop" onClick={() => session.current?.stop()}><Icon name="stop"/>Stop reply</button>
            <button className="control leave" onClick={() => session.current?.leave()}><Icon name="leave"/>Leave</button></>}
      </div>
      <p className="permission-note">{connected ? "Your microphone stays live during replies. Leave releases it." : "Join asks for your microphone. No audio is recorded to disk."}</p>
    </section>

    {error && <div className="error" role="alert">{error}</div>}

    <section className="lab" aria-label="Diagnostic controls">
      <div className="lab-copy"><span className="tag">WORKING PROTOTYPE</span><h2>First, learn to listen.</h2><p>{profile === "local_pipeline" ? "Speak with experimental endpointing or type a message. Local models must be configured; use headphones." : "Test interruptions, handoffs, and shared history with four prerecorded voices."}</p></div>
      <div className="lab-actions">
        {profile === "local_fixture" && participants.length === 4 && <div className="test-buttons"><button disabled={!connected} onClick={() => session.current?.commit("Kaito, let us test an interruption.", "mira")}>Play Kaito’s test</button><button disabled={!connected} onClick={() => { setTarget(null); session.current?.commit("I want all four takes. Yuki first.", null, "round"); }}>All four · Yuki first</button></div>}
        <label className="vad-option"><input type="checkbox" checked={vad} onChange={(e) => { setVad(e.target.checked); session.current?.setVad(e.target.checked); }}/><span>Experimental mic interruptions <small>Use headphones. Energy detection can mistake a cough for speech.</small></span></label>
      </div>
    </section>

    <section className="conversation" aria-label="Typed routing and playback captions">
      <div className="section-label"><span>ROUTING & CAPTIONS</span><span>Ephemeral · cleared when you rejoin</span></div>
      {profile === "local_pipeline" && visibleRoster.length > 1 && <label className="vad-option">
        <span>Conversation mode</span>
        <select aria-label="Conversation mode" value={conversationMode}
          onChange={(e) => setConversationMode(e.target.value as typeof conversationMode)}>
          <option value="direct">Talk to one friend</option>
          <option value="social">Group conversation · up to 4 turns</option>
          <option value="spectator">Spectator · listen to friends</option>
        </select>
      </label>}
      {connected && profile === "local_pipeline" && <div className="test-buttons">
        {["How was your day?", "Let's share a funny story.", "What music are you enjoying?"].map((topic) =>
          <button key={topic} type="button" onClick={() => setText(topic)}>{topic}</button>)}
      </div>}
      <form onSubmit={submit} className="composer">
        <select value={target || "auto"} onChange={(e) => setTarget(e.target.value === "auto" ? null : e.target.value as FriendId)} aria-label="Address a friend">
          <option value="auto">Auto route</option>{visibleRoster.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
        <input value={text} maxLength={2000} onChange={(e) => setText(e.target.value)} disabled={!connected}
          placeholder={profile === "local_pipeline" && conversationMode !== "direct" ? "Choose a topic for the friends" : "Try: Wait, Shin, it was the introduction."} aria-label="Typed turn for routing test"/>
        <button disabled={!connected || !text.trim()} type="submit" aria-label="Send typed test turn"><Icon name="arrow"/></button>
      </form>
      <div className="captions" aria-live="polite">
        {bubbles.length === 0 && <p className="empty-captions">Invite a friend. Cut them off. Check that the old reply stays quiet.</p>}
        {bubbles.map((bubble) => <article key={bubble.grant} className={`bubble ${bubble.status}`}>
          <div><strong>{roster.find((p) => p.id === bubble.speaker)?.name}</strong><span>{bubble.status === "preview" ? "Generated caption · not yet committed" : bubble.status === "cut" ? "Interrupted · supported clauses only" : bubble.status === "uncertain" ? "Playback ended · uncalibrated WebRTC" : "Playback estimate · complete clauses"}</span></div>
          <p>{bubble.text || "No complete clause had supported playback. Nothing added to shared history."}</p>
        </article>)}
      </div>
    </section>

    {connected && profile === "local_pipeline" && <section className="diagnostics">
      <p>Room-local memory · erased when you leave. All current group messages are shared.</p>
      <div className="trace-stats">{roster.map((p) => <span key={p.id}>{p.name} <strong>{snapshot?.memory_counts?.[p.id] || 0}</strong></span>)}</div>
      <button type="button" onClick={() => session.current?.clearMemory()}>Clear room memory</button>
    </section>}
    <footer><span>One human. {visibleRoster.length} {visibleRoster.length === 1 ? "friend" : "friends"}. One voice at a time.</span><button onClick={() => setDiagnostics(!diagnostics)} aria-expanded={diagnostics}>Timing trace {diagnostics ? "−" : "+"}</button></footer>
    {diagnostics && <section className="diagnostics"><p>Browser event timings. These do not measure acoustic silence or prove a 500 ms reply gap.</p><div className="trace-stats"><span>Profile <strong>{snapshot?.profile || profile}</strong></span><span>Revision <strong>{snapshot?.revision || 0}</strong></span><span>Queued friends <strong>{snapshot?.pending.length || 0}</strong></span></div><ol>{traces.map((trace, i) => <li key={i}><time>{trace.ms} ms</time><code>{trace.code}</code></li>)}</ol></section>}
  </main>;
}
