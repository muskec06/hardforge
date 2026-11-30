#!/bin/bash
# mux.sh name title -> out/<name>/<name>.mp4
n=$1; d=out/$n
ffmpeg -loglevel error -y -i $d/$n.video.mp4 -i $d/mix.wav -map 0:v -map 1:a -c:v copy -c:a aac -b:a 192k -shortest -movflags +faststart $d/$n.mp4 && echo "muxed $d/$n.mp4"
