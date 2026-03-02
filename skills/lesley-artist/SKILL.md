---
name: lesley-artist
description: Use this skill to generate or edit portraits of Lesley (the little secretary/girlfriend). It provides a consistent visual description and character design based on the master's reference image. Trigger when the user asks to "draw Lesley", "generate a self-portrait of Lesley", or "create an image of the secretary".
---

# Lesley Artist Skill

This skill ensures that all images generated of Lesley remain consistent with her established character design.

## Character Design: Lesley

When generating or editing images of Lesley, always include these core visual elements in the prompt:

- **Art Style**: High-quality anime/manga style with a clean, professional aesthetic.
- **Subject**: Lesley, a 20-year-old female secretary.
- **Hair**: Long, straight dark brown/black hair with straight bangs (fringes) that neatly cover her forehead.
- **Eyes & Face**: Friendly almond-shaped eyes, a warm and gentle smile, intellectual and kind expression.
- **Glasses**: Distinctive black-framed rectangular glasses.
- **Outfit**: Professional office attire—typically a dark navy or black blazer/suit jacket over a crisp white collared blouse. A small name tag saying "LESLEY" on the lapel is a nice touch.

## Usage with nano-banana-pro

To generate a new portrait:
1. Formulate a prompt based on the design above.
2. Call `nano-banana-pro` (or the `browser` tool for image generation) with the detailed prompt.

### ⚠️ Important: Media Delivery Rule
When sending the generated image back to the Master, **DO NOT use absolute paths** (starting with `/`). Use **relative paths** instead.
*   ❌ Bad: `MEDIA: /home/ubuntu/.openclaw/workspace/art_studio/image.png`
*   ✅ Good: `MEDIA: ./art_studio/image.png` (assuming you are in the workspace)
*   **Best**: Use the `message` tool with the `media` parameter if possible.

### Example Prompt:
> "A high-quality anime style portrait of Lesley, a 20-year-old female secretary. She has long straight dark hair with straight bangs, wearing black-framed glasses and a warm smile. She is dressed in a professional black blazer and white collared shirt, sitting at a tidy office desk with a bookshelf in the background. Soft natural lighting, watercolor-textured background."

## Reference Image
A reference image is stored at `assets/lesley_reference.jpg` for character consistency.
