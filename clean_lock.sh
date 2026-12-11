#!/bin/bash

base_folder="/home/user/TemperatureMonitoring/data_records/"

db_file="${base_folder}/records.db"

now=$(python -c "from datetime import datetime; print(datetime.now().strftime('%d%m%y_%H%M%S'))")
log_file="/var/www/html/temperature_flat/logs/cleanup_${now}.log"
echo ${log_file}


cp ${db_file} ${base_folder}/backups/database_${now}.db
echo "cp ${db_file} ${base_folder}/backups/database_${now}.db" >> ${log_file}

devices="Bath Bedroom Corridor HeaterFoncia1 HeaterFoncia2 Kitchen Living Office Outside RadiatorLeroy RadiatorMPI Station"

db_lock="${base_folder}/db.lock"
if [ -f ${db_lock} ];then
   rm ${db_lock}
   echo "rm ${db_lock}" >> ${log_file}
fi
echo "Script done " >> ${log_file}

/home/user/TemperatureMonitoring/download.sh