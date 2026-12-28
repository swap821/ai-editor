"""A look at GAGOS's face before the operator meets it (2026-12-28).

    python -m tools.face_look robot  <built face>   # every control, pressed once
    python -m tools.face_look states <built face>   # the rarer states, measured
    python -m tools.face_look being  <built face>   # the being's moments, as clips
    python -m tools.face_look reaction <built face> # how soon its body answers a key
    python -m tools.face_look card   <built face>   # what it costs the graphics card

The face is a build that asks the recorded answers. In ``frontend/``:

    VITE_API_BASE=http://127.0.0.1:8010 npx vite build --outDir <folder>

With ``NODE_ENV=development`` and ``--mode development`` it can also show a waiting
permission. Nothing here reaches GAGOS or a model, and it needs about 1.5 GB of memory.
"""
