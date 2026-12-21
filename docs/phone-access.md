# Using the app from a phone

The phone shows the pages; the computer does all the work, including the AI.

1. In `.env`, set `HOST=0.0.0.0`.
2. Start the app: `docker compose up -d`. Without Docker, start the backend as usual and the frontend with `npm run dev -- --host 0.0.0.0`.
3. Find the computer's address: `ipconfig` on Windows (line "IPv4 Address"), `ipconfig getifaddr en0` on macOS, `hostname -I` on Linux.
4. With the phone on the same Wi-Fi, open `http://<that address>:3000`.

If the page does not open, allow incoming TCP port 3000 in the computer's firewall, for private networks only. Some guest and office networks keep devices apart; then it cannot work.

## Good to know

- The computer must stay on, and both devices must be on the same network.
- The app is not reachable from the internet. Do not forward the port in your router: the connection is plain HTTP, so on a network you do not trust others could read it.
- Set `HOST` back to `127.0.0.1` when you no longer need phone access.
- Copying SQL with the button needs HTTPS in most phone browsers. Select the text instead.
