# QR Code Generator using generative AI

## Description
Q-Art is a QR Code generator that uses a website and user prompts as input and generates QR Art using Generative AI. The application utilizes the [Stable Diffusion Webui API](https://github.com/Mikubill/sd-webui-controlnet) to generate images based on a QR Code image, user prompts as well as additional parameters (Image quality, QR code weight).

## Architecture

The application is built using:
- Frontend: React / Redux
- Backend: Python / FastAPI
- Database: MongoDB
- AI Model: [Stable Diffusion](https://huggingface.co/runwayml/stable-diffusion-v1-5) / [ControlNet](https://huggingface.co/lllyasviel/ControlNet)

## Screenshots

![Screenshot 2023-10-26 at 5 00 05 PM](https://github.com/elgrimpo/q-art/assets/95504808/a412b2e7-24e4-456f-be5a-e7f79e0aa5ff)


![Screenshot 2023-10-26 at 5 04 22 PM](https://github.com/elgrimpo/q-art/assets/95504808/f9457dc7-2105-49aa-b87e-dd6322fe4649)


![Screenshot 2023-10-26 at 5 03 37 PM](https://github.com/elgrimpo/q-art/assets/95504808/826505fc-392a-4754-8862-679f4d2dc782)

## Image generation

Set `RUNWARE_KEY` in the local `.env` or in the Heroku config. The backend also
accepts `RUNWARE_API_KEY`. Generation uses the bundled Runware recipes in
`api/config/runware-recipes.json`. Keep `FAL_KEY` configured for paid unlock upscaling.
