#!/bin/bash

base_folder="/home/user/TemperatureMonitoring/data_records/"

db_file="${base_folder}/database.db"
today=`date --iso`

cp ${db_filer} ${base_folder}/backups/database_${today}.db

db_lock="${base_folder}/db.lock"
if [ -f ${db_lock} ];then
   rm db_lock
done


