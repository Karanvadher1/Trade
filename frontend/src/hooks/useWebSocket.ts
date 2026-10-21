import { useEffect, useRef, useCallback } from "react";

type MessageHandler = (data: unknown) => void;

/** Force reconnect if the socket goes quiet while we expect live market data. */
const STALE_MS = 12_000;
const PING_MS = 15_000;
const RECONNECT_MS = 2_000;

export function useWebSocket(url: string, onMessage: MessageHandler) {
  const wsRef = useRef<WebSocket | null>(null);
  const onMessageRef = useRef(onMessage);
  const intentionalCloseRef = useRef(false);
  const reconnectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const lastMessageAtRef = useRef<number>(Date.now());
  onMessageRef.current = onMessage;

  const clearReconnect = () => {
    if (reconnectTimerRef.current) {
      clearTimeout(reconnectTimerRef.current);
      reconnectTimerRef.current = null;
    }
  };

  const connect = useCallback(() => {
    clearReconnect();

    // Close any prior socket so we never leave a zombie listener.
    const prev = wsRef.current;
    wsRef.current = null;
    if (prev && prev.readyState < WebSocket.CLOSING) {
      try {
        prev.onclose = null;
        prev.onmessage = null;
        prev.onerror = null;
        prev.close();
      } catch {
        // ignore
      }
    }

    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    const host = window.location.host;
    const ws = new WebSocket(`${protocol}//${host}${url}`);

    ws.onopen = () => {
      lastMessageAtRef.current = Date.now();
    };

    ws.onmessage = (event) => {
      lastMessageAtRef.current = Date.now();
      try {
        const data = JSON.parse(event.data);
        onMessageRef.current(data);
      } catch {
        // ignore parse errors
      }
    };

    ws.onclose = () => {
      if (wsRef.current === ws) wsRef.current = null;
      if (intentionalCloseRef.current) return;
      clearReconnect();
      reconnectTimerRef.current = setTimeout(connect, RECONNECT_MS);
    };

    ws.onerror = () => {
      // onclose will reconnect
    };

    wsRef.current = ws;
  }, [url]);

  useEffect(() => {
    intentionalCloseRef.current = false;
    connect();

    const pingId = window.setInterval(() => {
      const ws = wsRef.current;
      if (ws?.readyState === WebSocket.OPEN) {
        try {
          ws.send(JSON.stringify({ type: "ping" }));
        } catch {
          // ignore
        }
      }
    }, PING_MS);

    // If no frames for STALE_MS, force a reconnect (half-open / proxy idle).
    const staleId = window.setInterval(() => {
      if (intentionalCloseRef.current) return;
      const ws = wsRef.current;
      const quietFor = Date.now() - lastMessageAtRef.current;
      if (quietFor < STALE_MS) return;
      if (ws && ws.readyState === WebSocket.CONNECTING) return;
      console.warn(`[ws] ${url} quiet for ${Math.round(quietFor / 1000)}s — reconnecting`);
      try {
        ws?.close();
      } catch {
        // ignore
      }
      if (!ws || ws.readyState === WebSocket.CLOSED) {
        connect();
      }
    }, 4_000);

    return () => {
      intentionalCloseRef.current = true;
      clearInterval(pingId);
      clearInterval(staleId);
      clearReconnect();
      const ws = wsRef.current;
      wsRef.current = null;
      ws?.close();
    };
  }, [connect, url]);
}
