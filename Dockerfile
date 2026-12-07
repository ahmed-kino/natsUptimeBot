FROM python:3.13-alpine

ENV PYTHONUNBUFFERED 1

RUN apk update && apk add libpq-dev make

ENV DJANGO_ENV=development

WORKDIR /code

COPY . /code/

RUN pip install --no-cache-dir -r requirements-dev.txt


RUN chmod +x entrypoint.sh

ENTRYPOINT ["./entrypoint.sh"]