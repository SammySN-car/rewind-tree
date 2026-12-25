/* A channel to the player program on this computer, see `link.js`. */

export function connect(id) {
  const socket = new WebSocket(`ws://${location.host}/ws/${id}`);
  const channel = {
    send(message) {
      if (socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify(message));
    },
    close() { socket.close(); },
  };
  socket.binaryType = "arraybuffer";
  socket.onmessage = ({data}) =>
    channel.onmessage?.(typeof data === "string" ? JSON.parse(data) : data);
  socket.onclose = () => channel.onclose?.();
  return channel;
}
