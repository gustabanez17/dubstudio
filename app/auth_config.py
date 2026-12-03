"""Login settings (public values: safe to commit).

Login goes through Supabase Auth (free plan), which talks to Google, Discord and e-mail for us.
Fill these in after creating the Supabase project (see README, "Login"). While they are empty the app
opens without login, using a single shared data folder.
"""
SUPABASE_URL = ""        # e.g. "https://abcdefghijklmnop.supabase.co"
SUPABASE_ANON_KEY = ""   # Project Settings -> API -> "anon" / publishable key (public by design)
CALLBACK_PORT = 53682    # add http://localhost:53682/callback to Supabase -> Authentication -> URL Configuration
