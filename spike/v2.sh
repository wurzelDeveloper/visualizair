#!/bin/bash
# usage: v2.sh gpu data host tag scenarios extra
cd "$(dirname "$0")/bench"; ./run.sh bench --gpu $1 --data $2 --hosts $3 --tag $4 --scenarios $5 --extra "dur=2&durS1=2&aa=0&$6" --timeout ${T2_TIMEOUT:-45} 2>&1 | grep -v 'peaks' | cut -c1-240
