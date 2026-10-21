// ---------- YouTube IFrame player (video mode) ----------
window.onYouTubeIframeAPIReady = () => {
  player = new YT.Player('player', {
    width: '100%', height: '100%',
    playerVars: { autoplay: 1, rel: 0, modestbranding: 1, playsinline: 1 },
    events: {
      onReady: () => {
        playerReady = true; applyVolume();
        if (pendingCue && videoMode) {
          const { opts, autoplay } = pendingCue;
          autoplay ? player.loadVideoById(opts) : player.cueVideoById(opts);
        }
        pendingCue = null;
      },
      onStateChange: e => {
        if (!videoMode) return;
        if (e.data === YT.PlayerState.ENDED) return songEnded();
        setPlaying(e.data === YT.PlayerState.PLAYING);
      },
      onError: () => videoFailed(),
    },
  });
};
// YouTube's player (~1 MB of scripts) is only loaded when you switch to video; audio-only never needs it.
let ytLoading = false;
function loadYouTube() {
  if (ytLoading) return;
  ytLoading = true;
  const s = document.createElement('script');
  s.src = 'https://www.youtube.com/iframe_api';
  document.head.appendChild(s);
}
if (videoMode) loadYouTube();

