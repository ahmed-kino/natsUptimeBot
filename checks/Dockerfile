FROM python:3.13-alpine


RUN apk update

WORKDIR /code

COPY . /code/

RUN pip install --no-cache-dir -r requirements.txt
