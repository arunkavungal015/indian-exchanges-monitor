# Step-by-Step Beginner Guide: Deploy Indian Exchanges Monitor Online

No coding or Linux server setup needed. You will use two free websites:
1. **GitHub** (to store your project files online)
2. **Render.com** (to run your app 24/7 and give you a public `https://...` link for your friends)

---

## Part 1: Put Your App Files on GitHub (5 Minutes)

1. Open [https://github.com](https://github.com) and click **Sign up** (or **Sign in** if you already have an account).
2. Once logged in, click the **`+`** icon at the top right -> **New repository**.
3. Fill in:
   - **Repository name**: `indian-exchanges-monitor`
   - Choose **Public** (or **Private** — both work with Render)
   - Click **Create repository**.
4. On the next screen, look for the blue link **`uploading an existing file`** and click it.
5. Open Windows File Explorer to:
   `C:\Users\arunk\.gemini\antigravity\scratch\nse-time-sales-streamer`
6. Select and drag-and-drop these items into the GitHub browser box:
   - `app` folder
   - `static` folder
   - `tests` folder
   - `Dockerfile`, `.dockerignore`, `.gitignore`, `render.yaml`, `requirements.txt`, `pyproject.toml`, `README.md`, `DEPLOY.md`
   > **IMPORTANT:** Do **NOT** drag `.venv`, `data`, or `.pytest_cache` (especially `.venv`, which is huge and only for your PC).
7. Wait for the files to finish uploading, then scroll down and click the green **Commit changes** button.

---

## Part 2: Launch Your Live Website on Render.com (3 Minutes)

1. Open [https://render.com](https://render.com) and click **Get Started for Free**.
2. Click **GitHub** to sign in using the GitHub account you just created (authorize Render when asked).
3. On your Render dashboard, click **New +** (top right) -> **Web Service**.
4. Find `indian-exchanges-monitor` in the list and click **Connect**.
5. Check these settings on the form:
   - **Name**: `indian-exchanges-monitor` (your URL will look like `https://indian-exchanges-monitor.onrender.com`)
   - **Language / Runtime**: **Docker**
   - **Instance Type**: **Free ($0/month)**
6. *(Optional)* Under **Environment Variables**:
   - Leave it blank if you want your friends to be able to pick any historical date freely.
   - Or add `ADMIN_PIN` (for example `4321`) if you want only yourself to trigger **Load Data** / **Load Latest EOD** while friends can still browse NSE & BSE, view fundamentals, and export CSV/PDF.
7. Click **Deploy Web Service** (at the bottom).
8. Wait ~2–3 minutes while Render builds your app. When you see **`Live`** in green at the top, click the `https://...onrender.com` link at the top left and share it with your friends!

---

## What to Expect on the Free Tier

- **Waking up after idle**: Free Render websites go to sleep after 15 minutes with no visitors. When you or a friend open the link after it sleeps, wait **20–40 seconds** for it to wake up and load the latest NSE EOD data automatically.
- **Updating your app later**: Whenever we make new changes to your app on your PC, just re-upload the changed files (usually `app` and `static`) to your GitHub repo (`Add file -> Upload files`) and Render will automatically rebuild and update your live link!
